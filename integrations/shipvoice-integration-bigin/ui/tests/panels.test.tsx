import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { WithHost, fakeHost } from "@shipvoice/sdk-ui/testing";
import bigin, { SyncPanel, type Settings } from "../src";

const SETTINGS: Settings = {
  problem: null,
  campaign: "New leads",
  campaigns: ["New leads", "Reactivation"],
  pipeline: null,
  pipelines: [
    { id: "pl1", name: "Sales Pipeline" },
    { id: "pl2", name: "Client Intake" },
  ],
  call_notes: true,
  refused: null,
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

test("Bigin adds one Sync tab between the console's Tools and Account", () => {
  expect(bigin.id).toBe("bigin");
  expect(bigin.contract).toBe("0.1");
  expect(bigin.tabs?.map((t) => t.label)).toEqual(["Sync"]);
  expect(bigin.Page).toBeUndefined();
});

test("sync shows the three settings as Bigin holds them, and no line when all is well", async () => {
  show({ "GET /settings": SETTINGS });
  const leads = await screen.findByRole("switch", { name: "Call new leads" });
  expect(leads.getAttribute("aria-checked")).toBe("true");
  expect(screen.getByRole("combobox", { name: "Campaign" }).textContent).toBe(
    "New leads",
  );
  expect(screen.getByRole("combobox", { name: "Pipeline" }).textContent).toBe(
    "Every pipeline",
  );
  expect(
    screen
      .getByRole("switch", { name: "Call notes" })
      .getAttribute("aria-checked"),
  ).toBe("true");
  expect(screen.queryByRole("alert")).toBeNull();
});

test("sync puts what needs attention in one line on top", async () => {
  show({
    "GET /settings": {
      ...SETTINGS,
      problem: {
        title: "New Bigin leads are not being called",
        detail: "Bigin refused to send new-contact alerts: No permission.",
      },
    },
  });
  expect(
    await screen.findByText("New Bigin leads are not being called"),
  ).toBeTruthy();
  expect(screen.getByText(/No permission\./)).toBeTruthy();
});

test("turning call notes off saves it and says so", async () => {
  const host = show({
    "GET /settings": SETTINGS,
    "POST /settings": { ...SETTINGS, call_notes: false },
  });
  fireEvent.click(await screen.findByRole("switch", { name: "Call notes" }));
  await waitFor(() =>
    expect(host.toasts).toEqual([
      { kind: "success", message: "Call notes no longer go to Bigin." },
    ]),
  );
  expect(host.calls.at(-1)).toEqual({
    method: "POST",
    path: "/settings",
    body: { call_notes: false },
  });
});

test("turning new leads off clears the campaign", async () => {
  const host = show({
    "GET /settings": SETTINGS,
    "POST /settings": { ...SETTINGS, campaign: null },
  });
  fireEvent.click(
    await screen.findByRole("switch", { name: "Call new leads" }),
  );
  await waitFor(() =>
    expect(host.calls.at(-1)?.body).toEqual({ campaign: null }),
  );
  await waitFor(() =>
    expect(screen.queryByRole("combobox", { name: "Campaign" })).toBeNull(),
  );
});

test("a change Bigin's side refuses is said, not cheered", async () => {
  const host = show({
    "GET /settings": SETTINGS,
    "POST /settings": { ...SETTINGS, refused: "No campaign is called Gone." },
  });
  fireEvent.click(await screen.findByRole("switch", { name: "Call notes" }));
  await waitFor(() =>
    expect(host.toasts).toEqual([
      { kind: "error", message: "No campaign is called Gone." },
    ]),
  );
});

test("sync says why it could not read Bigin's settings", async () => {
  show({});
  expect(
    await screen.findByText("Could not read Bigin's settings"),
  ).toBeTruthy();
});
