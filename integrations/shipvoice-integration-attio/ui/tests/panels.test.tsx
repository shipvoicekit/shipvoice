import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { WithHost, fakeHost } from "@shipvoice/sdk-ui/testing";
import attio, { SyncPanel, type Settings } from "../src";

const SETTINGS: Settings = {
  pipeline: null,
  lists: [{ id: "l-sales", name: "Sales pipeline", stages: ["Lead", "Won"] }],
  call_notes: true,
};

function show(responses: Record<string, unknown>) {
  const host = fakeHost({ responses });
  render(
    <WithHost host={host}>
      <SyncPanel />
    </WithHost>,
  );
  return host;
}

test("Attio adds one Sync tab between the console's Tools and Account", () => {
  expect(attio.id).toBe("attio");
  expect(attio.contract).toBe("0.1");
  expect(attio.tabs?.map((t) => t.label)).toEqual(["Sync"]);
});

test("sync shows no list linked yet and call notes on", async () => {
  show({ "GET /settings": SETTINGS });
  const list = await screen.findByRole("combobox", { name: "List" });
  expect(list.textContent).toBe("No list");
  expect(
    screen
      .getByRole("switch", { name: "Call notes" })
      .getAttribute("aria-checked"),
  ).toBe("true");
});

test("turning call notes off saves it and says so", async () => {
  const host = show({
    "GET /settings": SETTINGS,
    "POST /settings": { ...SETTINGS, call_notes: false },
  });
  fireEvent.click(await screen.findByRole("switch", { name: "Call notes" }));
  await waitFor(() =>
    expect(host.toasts).toEqual([
      { kind: "success", message: "Call notes no longer go to Attio." },
    ]),
  );
  expect(host.calls.at(-1)).toEqual({
    method: "POST",
    path: "/settings",
    body: { call_notes: false },
  });
});

test("a change Attio's side refuses is said, not cheered", async () => {
  // No answer for the POST: the host's call fails, as a refused change does.
  const host = show({ "GET /settings": SETTINGS });
  fireEvent.click(await screen.findByRole("switch", { name: "Call notes" }));
  await waitFor(() =>
    expect(host.toasts.map((t) => t.kind)).toEqual(["error"]),
  );
});

test("sync says why it could not read Attio's settings", async () => {
  show({});
  expect(
    await screen.findByText("Could not read Attio's settings"),
  ).toBeTruthy();
});
