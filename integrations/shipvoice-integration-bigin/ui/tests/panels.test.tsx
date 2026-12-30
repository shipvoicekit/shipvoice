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
  SettingsPanel,
  type Overview,
  type Settings,
} from "../src";

const SETTINGS: Settings = {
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
  writes: true,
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
      <SettingsPanel />
    </WithHost>,
  );
  return host;
}

test("Bigin opens on Overview, and Settings holds the account", () => {
  expect(bigin.id).toBe("bigin");
  expect(bigin.contract).toBe("0.1");
  expect(bigin.tabs?.map((t) => [t.label, t.account ?? false])).toEqual([
    ["Overview", false],
    ["Settings", true],
  ]);
  expect(bigin.Page).toBeUndefined();
});

test("sync shows the settings as Bigin holds them", async () => {
  show({ "GET /settings": SETTINGS });
  const pipeline = await screen.findByRole("combobox", { name: "Pipeline" });
  expect(pipeline.textContent).toBe("Every pipeline");
  expect(
    screen
      .getByRole("switch", { name: "Call notes" })
      .getAttribute("aria-checked"),
  ).toBe("true");
});

test("a new account only reads Bigin, and says so", async () => {
  show({ "GET /settings": { ...SETTINGS, writes: false } });
  const writes = await screen.findByRole("switch", { name: "Write to Bigin" });
  expect(writes.getAttribute("aria-checked")).toBe("false");
  expect(screen.getByText(/changes nothing there/)).toBeTruthy();
  expect(screen.getByText(/Deals come in from Bigin/)).toBeTruthy();
  // Nothing is noted in Bigin, so there is nothing to switch.
  expect(screen.queryByRole("switch", { name: "Call notes" })).toBeNull();
});

test("writing is turned on only after a yes", async () => {
  const host = show({
    "GET /settings": { ...SETTINGS, writes: false },
    "POST /settings": SETTINGS,
  });
  const writes = await screen.findByRole("switch", { name: "Write to Bigin" });
  fireEvent.click(writes);
  const asked = await screen.findByRole("alertdialog");
  expect(writes.getAttribute("aria-checked")).toBe("false");
  fireEvent.click(
    within(asked).getByRole("button", { name: "Write to Bigin" }),
  );
  await waitFor(() => expect(writes.getAttribute("aria-checked")).toBe("true"));
  expect(host.calls.at(-1)).toMatchObject({ body: { writes: true } });
});

const OVERVIEW: Overview = {
  problem: null,
  read_at: "2026-12-23T20:00:00Z",
  new: 3,
  days: [
    { day: "2026-12-22", deals: 1 },
    { day: "2026-12-23", deals: 2 },
  ],
  pipelines: [
    {
      id: "pl1/",
      name: "Client Intake",
      sub: null,
      new: 2,
      updated: 6,
      changed_at: "2026-12-23T19:00:00Z",
    },
    {
      id: "pl2/Renewals",
      name: "Sales",
      sub: "Renewals",
      new: 0,
      updated: 0,
      changed_at: null,
    },
  ],
};

const at = (days: number): string =>
  `GET /overview?days=${days}&zone=${encodeURIComponent(
    Intl.DateTimeFormat().resolvedOptions().timeZone,
  )}`;

function showOverview(responses: Record<string, Overview>) {
  render(
    <WithHost host={fakeHost({ responses })}>
      <OverviewPanel />
    </WithHost>,
  );
}

test("overview shows the new deals of the period picked, a row for each pipeline", async () => {
  showOverview({
    [at(7)]: OVERVIEW,
    [at(30)]: { ...OVERVIEW, new: 41 },
  });
  expect(
    await screen.findByRole("img", { name: "New deals per day, last 7 days" }),
  ).toBeTruthy();
  expect(screen.getByRole("definition").textContent).toBe("3");
  expect(screen.getByRole("row", { name: /^Client Intake 2 6 / })).toBeTruthy();
  expect(
    screen.getByRole("row", { name: /Sales ?Renewals 0 0 None/ }),
  ).toBeTruthy();

  const period = screen.getByRole("combobox", { name: "Period" });
  period.focus();
  fireEvent.keyDown(period, { key: "Enter" });
  const month = await screen.findByRole("option", { name: "Last 30 days" });
  month.focus();
  fireEvent.keyDown(month, { key: "Enter" });
  await vi.waitFor(() =>
    expect(screen.getByRole("definition").textContent).toBe("41"),
  );
});

test("overview puts what needs attention in one line on top", async () => {
  showOverview({
    [at(7)]: {
      ...OVERVIEW,
      problem: {
        title: "New contacts start no deal",
        detail: "Bigin no longer has the stage Proposal. Pick another.",
      },
    },
  });
  expect(await screen.findByText("New contacts start no deal")).toBeTruthy();
  expect(screen.getByText(/Pick another\./)).toBeTruthy();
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

test("a change Bigin's side refuses is said, not cheered", async () => {
  const host = show({
    "GET /settings": SETTINGS,
    "POST /settings": { ...SETTINGS, refused: "Bigin has no such pipeline." },
  });
  fireEvent.click(await screen.findByRole("switch", { name: "Call notes" }));
  await waitFor(() =>
    expect(host.toasts).toEqual([
      { kind: "error", message: "Bigin has no such pipeline." },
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

test("someone who cannot change the integration reads the settings only", async () => {
  render(
    <WithHost
      host={{
        ...fakeHost({ responses: { "GET /settings": SETTINGS } }),
        canChange: false,
      }}
    >
      <SettingsPanel />
    </WithHost>,
  );
  const pipeline = await screen.findByRole("combobox", { name: "Pipeline" });
  for (const control of [pipeline, ...screen.getAllByRole("switch")])
    expect((control as HTMLButtonElement).disabled).toBe(true);
});
