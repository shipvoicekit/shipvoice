import { render, screen } from "@testing-library/react";
import type { HostActions } from "@shipvoice/sdk-ui";
import { WithHost, fakeHost } from "@shipvoice/sdk-ui/testing";
import instantly, { MailboxesPanel } from "../src";

const boxes = [
  {
    id: "dana@outreach.test",
    address: "dana@outreach.test",
    warmup: "healthy",
    warmup_score: 98,
    daily_limit: 30,
    sent_today: 12,
    replies_7d: 4,
    campaigns: 1,
    problem: null,
  },
];

const team: HostActions = {
  people: () => Promise.resolve([{ id: "p1", name: "Dana" }]),
  outreach: {
    senders: () => Promise.resolve({ "dana@outreach.test": "p1" }),
    setSender: () => Promise.resolve(),
    addContacts: () => Promise.resolve({ added: 0, skipped: [] }),
  },
  searchContacts: () => Promise.resolve([]),
};

function shown(
  page: React.ReactNode,
  responses: Record<string, unknown>,
  actions?: HostActions,
) {
  const host = fakeHost({ responses, ...(actions ? { actions } : {}) });
  render(<WithHost host={host}>{page}</WithHost>);
  return host;
}

test("Instantly's page adds a Mailboxes tab", () => {
  expect(instantly.id).toBe("instantly");
  expect(instantly.tabs?.map((t) => t.label)).toEqual(["Mailboxes"]);
});

test("each mailbox shows how much it sent today, from Instantly alone", async () => {
  shown(<MailboxesPanel />, { "GET /mailboxes": boxes });
  expect(await screen.findByText("dana@outreach.test")).toBeTruthy();
  expect(screen.getByText("12 of 30")).toBeTruthy();
  expect(screen.getByText("Healthy 98")).toBeTruthy();
  expect(screen.queryByText("Sends as")).toBeNull();
});

test("a host that keeps the team shows who each mailbox sends as", async () => {
  shown(<MailboxesPanel />, { "GET /mailboxes": boxes }, team);
  expect(await screen.findByText("Sends as")).toBeTruthy();
  expect(await screen.findByText("Dana")).toBeTruthy();
});
