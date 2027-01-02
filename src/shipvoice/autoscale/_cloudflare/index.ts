// The fleet on Cloudflare: one Worker, a Durable Object per container.
//
//   Backend      one small always-on container with shipvoice's autoscale router.
//                It decides, once a second, how many workers to keep.
//   AgentWorker  one container per LiveKit worker, started when the backend asks for it.
//
// Routes (all need SHIPVOICE_AUTOSCALE_TOKEN as a Bearer token):
//
//   /autoscale/*              the backend's router: workers report here, `fleet status` reads
//   POST /workers/:id/start   the backend's launcher starts worker :id
//   POST /workers/:id/alive   a busy worker keeps its Durable Object (and container) awake
//   POST /fleet/down          stop the backend, then ask every worker to finish and exit
//   POST /fleet/up            start the backend again after a down
//   GET /fleet                whether the fleet is down, and which of the workers it had
//                             then still run: an old fleet finishing its calls after a switch
//
// A cron trigger wakes the backend every minute, so the fleet comes back on its own after
// a host restart. Nothing else here decides anything: the backend does.
import { DurableObject } from "cloudflare:workers";

interface Env {
  BACKEND: DurableObjectNamespace<Backend>;
  AGENT_WORKER: DurableObjectNamespace<AgentWorker>;
  SHIPVOICE_AUTOSCALE_TOKEN: string;
  AUTOSCALE_AGENT_NAME: string;
  AUTOSCALE_WORKER_VCPU: string;
  AUTOSCALE_WORKER_MEMORY_MIB: string;
}

const PORT = 8080;
// The containers get no request while they serve calls: the worker's keep-alive and the
// workers' reports keep these awake, and this is only the backstop.
const INACTIVITY_TIMEOUT_MS = 30 * 60 * 1000;
const READY_TIMEOUT_MS = 120_000;

// The containers get every var and secret of this Worker, your model keys included.
function settings(env: Env): Record<string, string> {
  return Object.fromEntries(
    Object.entries(env).filter((entry): entry is [string, string] => typeof entry[1] === "string"),
  );
}

async function waitForPort(container: Container, deadline: number): Promise<number> {
  const started = Date.now();
  const port = container.getTcpPort(PORT);
  while (Date.now() < deadline) {
    try {
      const r = await port.fetch("http://container/health", { signal: AbortSignal.timeout(1000) });
      await r.body?.cancel();
      if (r.ok) return Date.now() - started;
    } catch {
      // not listening yet
    }
    await scheduler.wait(200);
  }
  throw new Error(`container not ready on port ${PORT}`);
}

export class Backend extends DurableObject<Env> {
  private starting: Promise<void> | undefined;

  async ensure(origin?: string): Promise<boolean> {
    if (origin) await this.ctx.storage.put("origin", origin);
    if (await this.ctx.storage.get("down")) return false;
    const url = origin ?? ((await this.ctx.storage.get("origin")) as string | undefined);
    if (!url) return false; // first start: wait for a request that names the Worker's URL
    this.starting ??= this.start(url).finally(() => {
      this.starting = undefined;
    });
    await this.starting;
    return true;
  }

  private async start(url: string): Promise<void> {
    const container = this.ctx.container!;
    if (!container.running) {
      container.start({
        image: container.images.base,
        enableInternet: true,
        instance: "basic",
        // the same image as the workers, running the backend instead of the agent
        entrypoint: [
          "python", "-m", "uvicorn", "shipvoice.autoscale.cloudflare:backend", "--factory",
          "--host", "0.0.0.0", "--port", String(PORT),
        ],
        env: {
          ...settings(this.env),
          SHIPVOICE_AUTOSCALE_PROVIDER: "cloudflare",
          SHIPVOICE_AUTOSCALE_CLOUDFLARE_URL: url,
          PORT: String(PORT),
        },
      });
      this.ctx.waitUntil(
        container.monitor().catch((e: unknown) => console.error("backend stopped:", String(e))),
      );
    }
    await container.setInactivityTimeout(INACTIVITY_TIMEOUT_MS);
    await waitForPort(container, Date.now() + READY_TIMEOUT_MS);
  }

  override async fetch(request: Request): Promise<Response> {
    if (!(await this.ensure(new URL(request.url).origin))) {
      return new Response("the fleet is down: POST /fleet/down was called", { status: 503 });
    }
    const url = new URL(request.url);
    const forwarded = new Request(`http://container${url.pathname}${url.search}`, request);
    return this.ctx.container!.getTcpPort(PORT).fetch(forwarded);
  }

  async down(): Promise<string[]> {
    await this.ctx.storage.put("down", true);
    const container = this.ctx.container!;
    let ids: string[] = [];
    if (container.running) {
      try {
        const r = await container.getTcpPort(PORT).fetch("http://container/autoscale/fleet", {
          headers: { authorization: `Bearer ${this.env.SHIPVOICE_AUTOSCALE_TOKEN}` },
        });
        const fleet = (await r.json()) as { workers: { id: string }[] };
        ids = fleet.workers.map((w) => w.id);
      } catch (e) {
        console.error("could not read the fleet:", String(e));
      }
      container.signal(15); // SIGTERM: the backend stops starting workers
    }
    await this.ctx.storage.put("finishing", ids);
    return ids;
  }

  async up(): Promise<void> {
    await this.ctx.storage.delete("down");
    await this.ctx.storage.delete("finishing");
  }

  // Answered by the Durable Object, so it works while the backend's container is stopped.
  async status(): Promise<{ down: boolean; finishing: string[] }> {
    return {
      down: Boolean(await this.ctx.storage.get("down")),
      finishing: ((await this.ctx.storage.get("finishing")) as string[] | undefined) ?? [],
    };
  }
}

export class AgentWorker extends DurableObject<Env> {
  async begin(id: string, origin: string): Promise<Record<string, unknown>> {
    const container = this.ctx.container!;
    if (container.running) return { id, already: true };
    const asked = Date.now();
    container.start({
      image: container.images.base,
      enableInternet: true,
      instance: {
        vcpu: Number(this.env.AUTOSCALE_WORKER_VCPU),
        memoryMib: Number(this.env.AUTOSCALE_WORKER_MEMORY_MIB),
        diskMb: 4000,
      },
      env: {
        ...settings(this.env),
        SHIPVOICE_AUTOSCALE_ID: id,
        SHIPVOICE_AUTOSCALE_API: `${origin}/autoscale`,
        SHIPVOICE_AUTOSCALE_CLOUDFLARE_URL: origin,
        PORT: String(PORT),
      },
    });
    this.ctx.waitUntil(this.watch(id, origin));
    await container.setInactivityTimeout(INACTIVITY_TIMEOUT_MS);
    const readyMs = await waitForPort(container, asked + READY_TIMEOUT_MS);
    return { id, readyMs };
  }

  // The worker reports its own exit code; this covers a container that never got to.
  private async watch(id: string, origin: string): Promise<void> {
    try {
      await this.ctx.container!.monitor();
    } catch (e) {
      console.error(`worker ${id} stopped:`, String(e));
      await this.env.BACKEND.getByName("backend").fetch(
        new Request(`${origin}/autoscale/workers/${id}/gone`, {
          method: "POST",
          headers: {
            authorization: `Bearer ${this.env.SHIPVOICE_AUTOSCALE_TOKEN}`,
            "content-type": "application/json",
          },
          body: JSON.stringify({ reason: String(e).slice(0, 200) }),
        }),
      );
    }
  }

  async alive(): Promise<boolean> {
    return this.ctx.container?.running ?? false;
  }

  async finish(): Promise<boolean> {
    if (!this.ctx.container?.running) return false;
    this.ctx.container.signal(15); // SIGTERM: no new call, the live ones finish
    return true;
  }
}

export default {
  async fetch(request: Request, env: Env): Promise<Response> {
    if (
      !env.SHIPVOICE_AUTOSCALE_TOKEN ||
      request.headers.get("authorization") !== `Bearer ${env.SHIPVOICE_AUTOSCALE_TOKEN}`
    ) {
      return new Response("send SHIPVOICE_AUTOSCALE_TOKEN as a Bearer token", { status: 401 });
    }
    const url = new URL(request.url);
    const backend = env.BACKEND.getByName("backend");
    if (url.pathname.startsWith("/autoscale/")) return backend.fetch(request);

    const [, kind, id, action] = url.pathname.split("/");
    if (request.method === "GET" && kind === "fleet" && !id) {
      const { down, finishing } = await backend.status();
      const running = await Promise.all(
        finishing.map((w) => env.AGENT_WORKER.getByName(w).alive()),
      );
      return Response.json({
        down,
        workers: finishing.map((w, i) => ({ id: w, running: running[i] })),
      });
    }
    if (request.method !== "POST") return new Response("not found", { status: 404 });
    if (kind === "workers" && id && /^[\w-]{1,64}$/.test(id)) {
      const worker = env.AGENT_WORKER.getByName(id);
      if (action === "start") return Response.json(await worker.begin(id, url.origin));
      if (action === "alive") return Response.json({ running: await worker.alive() });
    }
    if (kind === "fleet" && id === "down") {
      const ids = await backend.down();
      const asked = await Promise.all(ids.map((w) => env.AGENT_WORKER.getByName(w).finish()));
      return Response.json({ backend: "stopping", workers: ids, asked: asked.filter(Boolean).length });
    }
    if (kind === "fleet" && id === "up") {
      await backend.up();
      return Response.json({ started: await backend.ensure(url.origin) });
    }
    return new Response("not found", { status: 404 });
  },

  async scheduled(_event: ScheduledController, env: Env, ctx: ExecutionContext): Promise<void> {
    ctx.waitUntil(env.BACKEND.getByName("backend").ensure());
  },
};
