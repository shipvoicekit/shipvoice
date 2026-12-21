import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import type { HostActions } from "@shipvoice/sdk-ui";
import { WithHost, fakeHost } from "@shipvoice/sdk-ui/testing";
import instantly, {
  CampaignsPanel,
  MailboxesPanel,
  type InstantlyCampaign,
} from "../src";
import { CampaignPeople } from "../src/CampaignPeople";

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

const campaign: InstantlyCampaign = {
  id: "c1",
  name: "Dentists in Ohio",
  status: "paused",
  leads: 40,
  sent: 200,
  replies: 10,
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

test("Instantly's page adds a Mailboxes and a Campaigns tab", () => {
  expect(instantly.id).toBe("instantly");
  expect(instantly.tabs?.map((t) => t.label)).toEqual([
    "Mailboxes",
    "Campaigns",
  ]);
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

test("campaigns are listed with their reply rate", async () => {
  shown(<CampaignsPanel />, {
    "GET /mailboxes": boxes,
    "GET /campaigns": [campaign],
  });
  expect(await screen.findByText("Dentists in Ohio")).toBeTruthy();
  expect(screen.getByText("5.0%")).toBeTruthy();
  expect(screen.getByText("Paused")).toBeTruthy();
  expect(screen.queryByText("Links per person")).toBeNull();
});

test("a campaign starts only after it is confirmed", async () => {
  const host = shown(<CampaignsPanel />, {
    "GET /mailboxes": boxes,
    "GET /campaigns": [campaign],
    "POST /campaign/start": { ...campaign, status: "active" },
  });
  fireEvent.click(await screen.findByRole("button", { name: "Start" }));
  expect(host.calls.some((c) => c.method === "POST")).toBe(false);
  fireEvent.click(await screen.findByRole("button", { name: "Start" }));
  await waitFor(() =>
    expect(host.calls).toContainEqual({
      method: "POST",
      path: "/campaign/start",
      body: { id: "c1" },
    }),
  );
  expect(await screen.findByText("Active")).toBeTruthy();
});

test("without a host's contacts, people are added by email", async () => {
  const added: number[] = [];
  const host = shown(
    <CampaignPeople
      projectId="proj_1"
      campaignId="c1"
      campaignName="Dentists in Ohio"
      open
      onOpenChange={() => undefined}
      onAdded={(n) => added.push(n)}
    />,
    { "POST /campaign/leads": { added: 2, skipped: [] } },
  );
  fireEvent.change(screen.getByLabelText("Emails"), {
    target: { value: "a@x.io\nb@x.io, a@x.io" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Add 2" }));
  await waitFor(() => expect(added).toEqual([2]));
  expect(host.calls).toContainEqual({
    method: "POST",
    path: "/campaign/leads",
    body: { id: "c1", leads: [{ email: "a@x.io" }, { email: "b@x.io" }] },
  });
});
