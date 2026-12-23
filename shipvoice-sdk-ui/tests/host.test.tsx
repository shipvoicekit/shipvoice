import { render, screen } from "@testing-library/react";
import { useEffect, useState } from "react";
import {
  HostLink,
  standaloneHost,
  useCanChange,
  useConnection,
  useHostActions,
  useHostApi,
  useProject,
  useTimeZone,
  useToast,
} from "../src";
import { WithHost, fakeHost } from "../src/testing";

function Pipelines() {
  const project = useProject();
  const connection = useConnection();
  return (
    <p>
      {project.name}: {connection ? connection.name : "not connected"}
    </p>
  );
}

test("a page reads the project and its connection from the console", () => {
  render(
    <WithHost host={fakeHost()}>
      <Pipelines />
    </WithHost>,
  );
  expect(screen.getByText("Sample project: Example")).toBeTruthy();
});

test("a page before any connection is saved sees none", () => {
  render(
    <WithHost host={fakeHost({ connection: null })}>
      <Pipelines />
    </WithHost>,
  );
  expect(screen.getByText("Sample project: not connected")).toBeTruthy();
});

test("a hook used outside the console says where it works", () => {
  const quiet = vi.spyOn(console, "error").mockImplementation(() => {});
  expect(() => render(<Pipelines />)).toThrow(/only inside a ShipVoice console page/);
  quiet.mockRestore();
});

test("a fake host records api calls and toasts for a plugin's tests", async () => {
  const host = fakeHost({ responses: { "GET /pipelines": [{ id: "p1" }] } });
  let api: ReturnType<typeof useHostApi> | undefined;
  let toast: ReturnType<typeof useToast> | undefined;
  function Grab() {
    api = useHostApi();
    toast = useToast();
    return null;
  }
  render(
    <WithHost host={host}>
      <Grab />
    </WithHost>,
  );
  await expect(api!.get("/pipelines")).resolves.toEqual([{ id: "p1" }]);
  await expect(api!.post("/deals", { name: "x" })).rejects.toThrow("no answer for POST /deals");
  toast!.success("Saved");
  expect(host.calls).toEqual([
    { method: "GET", path: "/pipelines" },
    { method: "POST", path: "/deals", body: { name: "x" } },
  ]);
  expect(host.toasts).toEqual([{ kind: "success", message: "Saved" }]);
});

test("a page asks the host for its own records through an action", async () => {
  const host = fakeHost({
    actions: { people: () => Promise.resolve([{ id: "p1", name: "Dana" }]) },
  });
  function Team() {
    const { people } = useHostActions();
    const [names, setNames] = useState<string | null>(null);
    useEffect(() => {
      void people?.().then((found) => setNames(found.map((p) => p.name).join(", ")));
    }, [people]);
    return <p>{names ?? "Loading"}</p>;
  }
  render(
    <WithHost host={host}>
      <Team />
    </WithHost>,
  );
  expect(await screen.findByText("Dana")).toBeTruthy();
});

test("a host with no actions offers none, so the page leaves that part out", () => {
  function Team() {
    const { people } = useHostActions();
    return <p>{people ? "Team" : "No team here"}</p>;
  }
  render(
    <WithHost host={fakeHost()}>
      <Team />
    </WithHost>,
  );
  expect(screen.getByText("No team here")).toBeTruthy();
});

test("a standalone host calls the served integration's own routes and nothing else", async () => {
  const seen: string[] = [];
  const host = standaloneHost({
    base: "/instantly/",
    integration: "instantly",
    fetch: (input) => {
      seen.push(String(input));
      return Promise.resolve(new Response(JSON.stringify({ ok: true })));
    },
  });
  await expect(host.api.get("/campaigns")).resolves.toEqual({ ok: true });
  expect(seen).toEqual(["/instantly/x/campaigns"]);
  expect(host.actions).toBeUndefined();
  expect(host.connection?.status).toBe("connected");
});

test("a host with no actions gives the same empty actions every render", () => {
  const seen: object[] = [];
  function Page({ round }: { round: number }) {
    seen.push(useHostActions());
    return <p>{round}</p>;
  }
  const host = fakeHost();
  const { rerender } = render(
    <WithHost host={host}>
      <Page round={1} />
    </WithHost>,
  );
  rerender(
    <WithHost host={host}>
      <Page round={2} />
    </WithHost>,
  );
  expect(seen[0]).toBe(seen[1]);
});

function Record() {
  return (
    <p>
      <HostLink to={{ contact: "c1" }}>Daniel Kim</HostLink>
      <span>{useCanChange() ? "may change" : "may only read"}</span>
      <span>{useTimeZone()}</span>
    </p>
  );
}

test("a page follows the host's links, zone and what the person may do", () => {
  render(
    <WithHost
      host={fakeHost({
        canChange: false,
        timeZone: "America/Toronto",
        Link: ({ to, children }) => (
          <a href={typeof to === "object" && "contact" in to ? `/c/${to.contact}` : "/"}>
            {children}
          </a>
        ),
      })}
    >
      <Record />
    </WithHost>,
  );
  expect(screen.getByRole("link", { name: "Daniel Kim" }).getAttribute("href")).toBe("/c/c1");
  expect(screen.getByText("may only read")).toBeTruthy();
  expect(screen.getByText("America/Toronto")).toBeTruthy();
});

test("a page on a host without records shows the words, not a dead link", () => {
  render(
    <WithHost host={fakeHost()}>
      <Record />
    </WithHost>,
  );
  expect(screen.queryByRole("link")).toBeNull();
  expect(screen.getByText("Daniel Kim")).toBeTruthy();
  expect(screen.getByText("may change")).toBeTruthy();
});
