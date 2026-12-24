import {
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { WithHost, fakeHost } from "@shipvoice/sdk-ui/testing";
import bigin, {
  OverviewPanel,
  SetupPanel,
  type Overview,
  type Settings,
} from "../src";

const SETTINGS: Settings = {
  campaign: "New leads",
  campaigns: ["New leads", "Reactivation"],
  pipeline: null,
  pipelines: [
    {
      id: "pl1",
      name: "Sales Pipeline",
      subs: [
        { name: "New business", stages: ["Qualification", "Proposal"] },
        { name: "Renewals", stages: ["Proposal"] },
      ],
    },
    {
      id: "pl2",
      name: "Client Intake",
      subs: [{ name: "Intake", stages: ["New enquiry", "Signed"] }],
    },
  ],
  deal: null,
  call_notes: true,
  refused: null,
};

// Radix Select scrolls its options into view; jsdom has no layout.
Element.prototype.scrollIntoView ??= () => undefined;
// Charts measure themselves, which jsdom does not do.
globalThis.ResizeObserver ??= class {
  observe() {}
  unobserve() {}
  disconnect() {}
};

function show(responses: Record<string, unknown>) {
  const host = fakeHost({ responses });
  render(
    <WithHost host={host}>
      <SetupPanel />
    </WithHost>,
  );
  return host;
}

test("Bigin opens on Overview, and Setup holds the account", () => {
  expect(bigin.id).toBe("bigin");
  expect(bigin.contract).toBe("0.1");
  expect(bigin.tabs?.map((t) => [t.label, t.account ?? false])).toEqual([
    ["Overview", false],
    ["Setup", true],
  ]);
  expect(bigin.Page).toBeUndefined();
});

test("sync shows the settings as Bigin holds them", async () => {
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
});

const OVERVIEW: Overview = {
  problem: null,
  boards: [
    {
      id: "pl1/Renewals",
      name: "Sales Pipeline, Renewals",
      stages: [
        { name: "Qualification", deals: 5 },
        { name: "Proposal", deals: 2 },
      ],
    },
    {
      id: "pl2/Intake",
      name: "Client Intake",
      stages: [{ name: "New enquiry", deals: 1 }],
    },
  ],
};

function showOverview(overview: Overview) {
  render(
    <WithHost host={fakeHost({ responses: { "GET /overview": overview } })}>
      <OverviewPanel />
    </WithHost>,
  );
}

test("overview counts the deals at each stage of the pipeline picked", async () => {
  showOverview(OVERVIEW);
  expect(
    await screen.findByRole("img", { name: "Qualification: 5, Proposal: 2" }),
  ).toBeTruthy();
  expect(screen.getByRole("definition").textContent).toBe("7");
  expect(screen.queryByRole("alert")).toBeNull();

  const pipeline = screen.getByRole("combobox", { name: "Pipeline" });
  pipeline.focus();
  fireEvent.keyDown(pipeline, { key: "Enter" });
  const intake = await screen.findByRole("option", { name: "Client Intake" });
  intake.focus();
  fireEvent.keyDown(intake, { key: "Enter" });
  expect(
    await screen.findByRole("img", { name: "New enquiry: 1" }),
  ).toBeTruthy();
});

test("overview puts what needs attention in one line on top", async () => {
  showOverview({
    boards: [],
    problem: {
      title: "New Bigin leads are not being called",
      detail: "Bigin refused to send new-contact alerts: No permission.",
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

test("a deal for new contacts waits for a stage, then saves it", async () => {
  const deal = { pipeline: "pl1", sub: "Renewals", stage: "Proposal" };
  const host = show({
    "GET /settings": SETTINGS,
    "POST /settings": { ...SETTINGS, deal },
  });
  fireEvent.click(
    await screen.findByRole("switch", {
      name: "Start a deal for new contacts",
    }),
  );
  expect(host.calls.filter((c) => c.method === "POST")).toEqual([]);

  const stage = screen.getByRole("combobox", { name: "Stage" });
  stage.focus();
  fireEvent.keyDown(stage, { key: "Enter" });
  const renewals = await screen.findByRole("group", {
    name: "Sales Pipeline, Renewals",
  });
  const option = within(renewals).getByRole("option", { name: "Proposal" });
  option.focus();
  fireEvent.keyDown(option, { key: "Enter" });

  await waitFor(() =>
    expect(host.toasts).toEqual([
      { kind: "success", message: "New contacts start in Proposal." },
    ]),
  );
  expect(host.calls.at(-1)?.body).toEqual({ deal });
});

test("only the pipeline kept in step offers its stages", async () => {
  show({
    "GET /settings": {
      ...SETTINGS,
      pipeline: "pl2",
      deal: { pipeline: "pl2", sub: "Intake", stage: "New enquiry" },
    },
  });
  const stage = await screen.findByRole("combobox", { name: "Stage" });
  expect(stage.textContent).toBe("New enquiry");
  stage.focus();
  fireEvent.keyDown(stage, { key: "Enter" });
  await screen.findByRole("group", { name: "Client Intake" });
  expect(screen.queryByRole("group", { name: /Sales Pipeline/ })).toBeNull();
});
