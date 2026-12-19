import { render, screen } from "@testing-library/react";
import { AccountBlock, ToolsBlock, useConnection, useHostApi, useProject, useToast } from "../src";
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

test("a page places the console's account and tools blocks wherever it wants them", () => {
  function Page() {
    return (
      <div>
        <h2>Overview</h2>
        <AccountBlock />
        <ToolsBlock />
      </div>
    );
  }
  const host = fakeHost({
    blocks: { Account: () => <p>Account from the console</p> },
  });
  render(
    <WithHost host={host}>
      <Page />
    </WithHost>,
  );
  expect(screen.getByText("Account from the console")).toBeTruthy();
  expect(screen.getByRole("region", { name: "Tools" })).toBeTruthy();
});
