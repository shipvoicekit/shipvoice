import {
  cleanup,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { HostActions, HostLinkProps } from "@shipvoice/sdk-ui";
import { fakeHost, WithHost } from "@shipvoice/sdk-ui/testing";
import type { ComponentType } from "react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

import ui, {
  LeadsPanel,
  OverviewPanel,
  SettingsPanel,
  type FormLead,
  type FormLeadPage,
  type FormLeadQuery,
  type LeadCounts,
  type LeadFormsState,
} from "../src/index.js";

const LEAD: FormLead = {
  id: "l1",
  at: "2026-12-23T15:00:00Z",
  name: "Daniel Kim",
  phone: "+16135550177",
  email: null,
  form: "Free implant consult",
  answers: [
    { question: "When would you like to start?", answers: ["This month"] },
  ],
  contact: null,
  prospect: { id: "p1", name: "Daniel Kim" },
};

const api = {
  read: vi.fn<() => Promise<LeadFormsState>>(),
  readNow: vi.fn<() => Promise<LeadFormsState>>(),
  change: vi.fn<() => Promise<LeadFormsState>>(),
  counts: vi.fn<(days: number | null) => Promise<LeadCounts>>(),
  leads: vi.fn<(query: FormLeadQuery) => Promise<FormLeadPage>>(),
};
const Link = ({ to, children }: HostLinkProps) => (
  <a href={`#${JSON.stringify(to)}`}>{children}</a>
);

function draw(Panel: ComponentType, actions: HostActions = { leadForms: api }) {
  render(
    <WithHost host={fakeHost({ actions, Link })}>
      <Panel />
    </WithHost>,
  );
}

const person = (n: number): FormLead => ({
  ...LEAD,
  id: `l${n}`,
  name: `Person ${n}`,
  prospect: { id: `p${n}`, name: `Person ${n}` },
});

beforeEach(() => {
  for (const f of Object.values(api)) f.mockReset();
  api.leads.mockResolvedValue({ leads: [LEAD], total: 1 });
});
afterEach(cleanup);

// Radix asks for these; jsdom has neither.
Element.prototype.hasPointerCapture ??= () => false;
Element.prototype.scrollIntoView ??= () => undefined;

const show = () => draw(LeadsPanel);
const asked = () => api.leads.mock.lastCall?.[0] as FormLeadQuery;

it("opens a lead's row to everything its form collected, and closes it again", async () => {
  const user = userEvent.setup();
  show();

  const button = await screen.findByRole("button", {
    name: "What Daniel Kim filled in",
  });
  expect(screen.queryByText("When would you like to start?")).toBeNull();

  await user.click(screen.getByText("Prospect"));
  expect(button.getAttribute("aria-expanded")).toBe("true");
  const said = screen.getByLabelText("What Daniel Kim filled in", {
    selector: "dl",
  });
  expect(within(said).getByText("+16135550177")).toBeTruthy();
  expect(within(said).getByText("When would you like to start?")).toBeTruthy();
  expect(within(said).getByText("This month")).toBeTruthy();
  // The form asked for no email, so none is shown as missing.
  expect(within(said).queryByText("Email")).toBeNull();

  button.focus();
  await user.keyboard("{Enter}");
  expect(screen.queryByText("When would you like to start?")).toBeNull();
});

it("asks the host for the next page, and starts again when sorted or searched", async () => {
  const user = userEvent.setup();
  api.leads.mockImplementation((q) =>
    Promise.resolve({
      leads: Array.from({ length: 10 }, (_, i) => person(q.offset + i)),
      total: 60,
    }),
  );
  show();

  expect(await screen.findByText("1 to 10 of 60")).toBeTruthy();
  expect(asked()).toMatchObject({ sort: "at", down: true, offset: 0 });
  await user.click(screen.getByRole("button", { name: "Next" }));
  expect(await screen.findByText("Person 10")).toBeTruthy();
  expect(asked().offset).toBe(10);

  await user.click(screen.getByRole("button", { name: "Lead" }));
  await waitFor(() =>
    expect(asked()).toMatchObject({ sort: "name", down: false, offset: 0 }),
  );

  await user.type(screen.getByLabelText("Search leads"), "kim");
  await waitFor(() => expect(asked()).toMatchObject({ q: "kim", offset: 0 }));
});

it("shows a lead nobody can reach as not added, and links to nobody", async () => {
  api.leads.mockResolvedValue({
    leads: [{ ...LEAD, phone: null, email: null, prospect: null }],
    total: 1,
  });
  show();
  expect(await screen.findByText("Not added")).toBeTruthy();
  expect(screen.queryByRole("link")).toBeNull();
});

const SYNC: LeadFormsState = {
  pages: [{ id: "g1", name: "Brightsmile Dental" }],
  forms: [
    {
      id: "f1",
      name: "Whitening",
      page: "Brightsmile Dental",
      asks_phone: true,
      asks_email: true,
      leads: 38,
      last_lead_at: null,
    },
  ],
  settings: { tags: [], tag_form: true },
  last_read_at: "2026-12-23T15:00:00Z",
  next_read_at: null,
  problem: null,
};
const COUNTS = {
  leads: 23,
  days: [
    { day: "2026-12-22", leads: 9 },
    { day: "2026-12-23", leads: 14 },
  ],
};
const overview = (sync: LeadFormsState) => {
  api.read.mockResolvedValue(sync);
  api.counts.mockResolvedValue(COUNTS);
  draw(OverviewPanel);
};

it("names a form's page only when the client has more than one", async () => {
  overview(SYNC);
  expect(await screen.findByText("Whitening")).toBeTruthy();
  expect(screen.queryByText("Brightsmile Dental")).toBeNull();
});

it("shows the page of each form when there are several", async () => {
  overview({
    ...SYNC,
    pages: [...SYNC.pages, { id: "g2", name: "Brightsmile Kids" }],
  });
  expect(await screen.findByText("Brightsmile Dental")).toBeTruthy();
});

it("shows which way to reach people each form asks for, and which asks for none", async () => {
  const form = SYNC.forms[0]!;
  overview({
    ...SYNC,
    forms: [
      form,
      { ...form, id: "f2", name: "Implants", asks_email: false },
      {
        ...form,
        id: "f3",
        name: "Special",
        asks_phone: false,
        asks_email: false,
      },
      { ...form, id: "f4", name: "Unread", asks_phone: null, asks_email: null },
    ],
  });
  const row = async (name: string): Promise<string | null | undefined> =>
    (await screen.findByText(name)).closest("tr")?.cells[1]?.textContent;
  expect(await row("Whitening")).toBe("Phone, Email");
  expect(await row("Implants")).toBe("Phone");
  expect(await row("Special")).toBe("No phone or email");
  expect(await row("Unread")).toBe("");
  expect(
    screen.getByText(/must ask for a phone number or an email/),
  ).toBeTruthy();
});

it("says a page has no forms yet, and why Meta was not read", async () => {
  overview({
    ...SYNC,
    forms: [],
    last_read_at: null,
    problem: "The token has expired.",
  });
  expect(await screen.findByText("No forms yet")).toBeTruthy();
  expect(screen.getByText("Not read yet")).toBeTruthy();
  expect(screen.getByText("The token has expired.")).toBeTruthy();
});

it("counts and draws the period picked, a week to begin with", async () => {
  const user = userEvent.setup();
  overview(SYNC);
  expect(
    await screen.findByRole("img", { name: "Leads per day, last 7 days" }),
  ).toBeTruthy();
  expect(api.counts).toHaveBeenLastCalledWith(7);
  expect(screen.getByText("23", { selector: "dd" })).toBeTruthy();
  expect(screen.queryByText("Prospects")).toBeNull();
  expect(screen.queryByText("Contacts")).toBeNull();

  api.counts.mockResolvedValue({ ...COUNTS, leads: 61 });
  await user.click(screen.getByRole("combobox", { name: "Period" }));
  await user.click(await screen.findByRole("option", { name: "All time" }));
  expect(await screen.findByText("61", { selector: "dd" })).toBeTruthy();
  expect(api.counts).toHaveBeenLastCalledWith(null);
});

it("asks only for tags: a board and its card are the CRM's", async () => {
  api.read.mockResolvedValue(SYNC);
  draw(SettingsPanel);
  expect(await screen.findByLabelText("Tags for every lead")).toBeTruthy();
  expect(
    screen.getByRole("switch", { name: "Tag with the form's name" }),
  ).toBeTruthy();
  expect(screen.queryByRole("combobox")).toBeNull();
});

it("is Overview, Leads and Settings, with the account under Settings", () => {
  expect(ui.id).toBe("meta_leads");
  expect(ui.tabs?.map((tab) => tab.id)).toEqual([
    "overview",
    "leads",
    "settings",
  ]);
  expect(ui.tabs?.filter((tab) => tab.account).map((tab) => tab.id)).toEqual([
    "settings",
  ]);
});

it("reads again after a failed read, and says where leads live outside ShipVoice Pro", async () => {
  const user = userEvent.setup();
  api.read.mockRejectedValueOnce(new Error("offline")).mockResolvedValue(SYNC);
  api.counts.mockResolvedValue(COUNTS);
  draw(OverviewPanel);
  await user.click(await screen.findByRole("button", { name: "Try again" }));
  expect(await screen.findByText("Whitening")).toBeTruthy();
  cleanup();

  draw(LeadsPanel, {});
  expect(
    screen.getByText("Leads show here inside ShipVoice Pro."),
  ).toBeTruthy();
});
