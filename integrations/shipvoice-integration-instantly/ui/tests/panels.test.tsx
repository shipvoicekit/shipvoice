import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { WithHost, fakeHost } from "@shipvoice/sdk-ui/testing";
import instantly, {
  CampaignsPanel,
  MailboxesPanel,
  type InstantlyCampaign,
  type InstantlyState,
} from "../src";

const state: InstantlyState = {
  connected: true,
  problem: null,
  last_sync_at: null,
  key_last4: "ab12",
  links: null,
  people: [
    { id: "p1", name: "Dana" },
    { id: "p2", name: "Sam" },
  ],
  mailboxes: [
    {
      id: "mb_1",
      address: "dana@outreach.test",
      sends_as_id: "p1",
      sends_as_name: "Dana",
      warmup: "healthy",
      warmup_score: 98,
      daily_limit: 30,
      sent_today: 12,
      replies_7d: 4,
      campaigns: 1,
      problem: null,
    },
  ],
};

const campaign: InstantlyCampaign = {
  id: "c1",
  name: "Dentists in Ohio",
  status: "paused",
  leads: 40,
  sent: 200,
  replies: 10,
};

const READ = "GET console:/projects/proj_1/instantly";

function shown(
  Panel: () => React.ReactNode,
  responses: Record<string, unknown>,
) {
  const host = fakeHost({ responses });
  render(
    <WithHost host={host}>
      <Panel />
    </WithHost>,
  );
  return host;
}

test("Instantly's page adds a Mailboxes and a Campaigns tab", () => {
  expect(instantly.id).toBe("instantly");
  expect(instantly.tabs?.map((t) => t.label)).toEqual([
    "Mailboxes",
    "Campaigns",
  ]);
});

test("each mailbox shows who it sends as and how much it sent today", async () => {
  shown(MailboxesPanel, { [READ]: state });
  expect(await screen.findByText("dana@outreach.test")).toBeTruthy();
  expect(screen.getByText("12 of 30")).toBeTruthy();
  expect(screen.getByText("Healthy 98")).toBeTruthy();
});

test("a workspace that is not connected says how to connect it", async () => {
  shown(MailboxesPanel, {
    [READ]: { ...state, connected: false, mailboxes: [] },
  });
  expect(await screen.findByText("Instantly is not connected")).toBeTruthy();
});

test("campaigns are listed with their reply rate", async () => {
  shown(CampaignsPanel, {
    [READ]: state,
    "GET console:/projects/proj_1/instantly/campaigns": [campaign],
  });
  expect(await screen.findByText("Dentists in Ohio")).toBeTruthy();
  expect(screen.getByText("5.0%")).toBeTruthy();
  expect(screen.getByText("Paused")).toBeTruthy();
});

test("a campaign starts only after it is confirmed", async () => {
  const host = shown(CampaignsPanel, {
    [READ]: state,
    "GET console:/projects/proj_1/instantly/campaigns": [campaign],
    "POST console:/projects/proj_1/instantly/campaigns/c1/start": {
      ...campaign,
      status: "active",
    },
  });
  fireEvent.click(await screen.findByRole("button", { name: "Start" }));
  expect(host.calls.some((c) => c.method === "POST")).toBe(false);
  fireEvent.click(await screen.findByRole("button", { name: "Start" }));
  await waitFor(() =>
    expect(host.calls).toContainEqual({
      method: "POST",
      path: "/projects/proj_1/instantly/campaigns/c1/start",
      body: undefined,
      on: "console",
    }),
  );
  expect(await screen.findByText("Active")).toBeTruthy();
});
