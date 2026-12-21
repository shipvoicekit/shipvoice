import { HostApiError, isOwnPath, scopedApi } from "../src";

const BASE = "/api/v1/projects/proj_1/integrations/bigin";

function fetchReturning(status: number, body: unknown) {
  const calls: { url: string; init: RequestInit }[] = [];
  const impl = (async (url: string, init: RequestInit) => {
    calls.push({ url, init });
    return new Response(body === null ? null : JSON.stringify(body), { status });
  }) as unknown as typeof fetch;
  return { impl, calls };
}

test("a call goes under the integration's own routes with the person's session", async () => {
  const { impl, calls } = fetchReturning(200, { ok: true });
  await expect(scopedApi(`${BASE}/`, impl).post("/deals", { name: "Acme" })).resolves.toEqual({
    ok: true,
  });
  expect(calls[0]!.url).toBe(`${BASE}/deals`);
  expect(calls[0]!.init.method).toBe("POST");
  expect(calls[0]!.init.credentials).toBe("include");
  expect(calls[0]!.init.body).toBe('{"name":"Acme"}');
});

test.each([
  "../attio/keys",
  "/../attio",
  "/a/../../x",
  "//evil.example/x",
  "https://evil.example/x",
])(
  "a path that leaves the integration's routes ('%s') is refused before any request",
  async (path) => {
    const { impl, calls } = fetchReturning(200, {});
    await expect(scopedApi(BASE, impl).get(path)).rejects.toBeInstanceOf(HostApiError);
    expect(calls).toHaveLength(0);
    expect(isOwnPath(path)).toBe(false);
  },
);

test("a refused request carries the Control Plane's reason and status", async () => {
  const { impl } = fetchReturning(409, { detail: "Pipeline already exists" });
  const error = await scopedApi(BASE, impl)
    .post("/pipelines")
    .catch((e: unknown) => e);
  expect(error).toBeInstanceOf(HostApiError);
  expect((error as HostApiError).message).toBe("Pipeline already exists");
  expect((error as HostApiError).status).toBe(409);
});

test("an empty answer reads as null", async () => {
  const { impl } = fetchReturning(204, null);
  await expect(scopedApi(BASE, impl).delete("/deals/d1")).resolves.toBeNull();
});

test("put stays under the integration's routes", async () => {
  const seen: string[] = [];
  const api = scopedApi("/base", async (input, init) => {
    seen.push(`${init?.method} ${String(input)}`);
    return new Response("{}", { status: 200 });
  });
  await api.put("/settings", { on: true });
  await expect(api.put("/../escape", {})).rejects.toThrow("outside");
  expect(seen).toEqual(["PUT /base/settings"]);
});
