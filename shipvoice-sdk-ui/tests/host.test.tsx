import { render, screen } from "@testing-library/react";
import { useEffect, useState } from "react";
import { useConnection, useHostApi, useProject, useConsoleApi, useToast } from "../src";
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

test("a page reaches Pro's own routes, kept apart from the integration's", async () => {
  const host = fakeHost({ responses: { "GET console:/projects/proj_1/gmail": [{ id: "mb_1" }] } });
  function Mailboxes() {
    const api = useConsoleApi();
    const [count, setCount] = useState<number | null>(null);
    useEffect(() => {
      void api.get<unknown[]>("/projects/proj_1/gmail").then((list) => setCount(list.length));
    }, [api]);
    return <p>{count === null ? "Loading" : `${count} mailbox`}</p>;
  }
  render(
    <WithHost host={host}>
      <Mailboxes />
    </WithHost>,
  );
  expect(await screen.findByText("1 mailbox")).toBeTruthy();
  expect(host.calls).toEqual([{ method: "GET", path: "/projects/proj_1/gmail", on: "console" }]);
});

test("a console without its own routes for pages says to update Pro", () => {
  const { consoleApi: _gone, ...older } = fakeHost();
  function Page() {
    useConsoleApi();
    return null;
  }
  expect(() =>
    render(
      <WithHost host={older}>
        <Page />
      </WithHost>,
    ),
  ).toThrow("Update ShipVoice Pro");
});
