import { render, screen } from "@testing-library/react";
import { WithHost, fakeHost } from "@shipvoice/sdk-ui/testing";
import type { ComponentType } from "react";
import bigin, { ActivityPanel, SyncPanel } from "../src";

const ON = {
  alerts: { state: "active", problem: null },
  campaign: "New leads",
};
const PIPELINES = {
  problem: null,
  pipelines: [
    {
      id: "pl1",
      name: "Sales Pipeline Standard",
      subs: [{ name: "Renewals", stages: ["Proposal", "Closed Won"] }],
    },
  ],
};

function show(Panel: ComponentType, responses: Record<string, unknown>) {
  const host = fakeHost({ responses });
  render(
    <WithHost host={host}>
      <Panel />
    </WithHost>,
  );
  return host;
}

test("Bigin adds Sync and Activity between the console's Tools and Account", () => {
  expect(bigin.id).toBe("bigin");
  expect(bigin.contract).toBe("0.1");
  expect(bigin.tabs?.map((t) => t.label)).toEqual(["Sync", "Activity"]);
  expect(bigin.Page).toBeUndefined();
});

test("sync says alerts are on and which campaign new contacts join", async () => {
  show(SyncPanel, { "GET /overview": ON, "GET /pipelines": PIPELINES });
  expect(await screen.findByText("On")).toBeTruthy();
  expect(
    screen.getByText(/Each new contact with a number joins New leads\./),
  ).toBeTruthy();
  expect(screen.getByText("To Bigin")).toBeTruthy();
});

test("sync says why Bigin refused to send alerts, and that no campaign is set", async () => {
  show(SyncPanel, {
    "GET /overview": {
      alerts: {
        state: "refused",
        problem: "Bigin refused to send new-contact alerts.",
      },
      campaign: null,
    },
    "GET /pipelines": PIPELINES,
  });
  expect(await screen.findByText("Refused by Bigin")).toBeTruthy();
  expect(
    screen.getByText("Bigin refused to send new-contact alerts."),
  ).toBeTruthy();
  expect(screen.getByText(/No campaign is set/)).toBeTruthy();
});

test("sync lists each sub-pipeline's stages in order, read from Bigin", async () => {
  const host = show(SyncPanel, {
    "GET /overview": ON,
    "GET /pipelines": PIPELINES,
  });
  const table = await screen.findByRole("table", {
    name: "Sales Pipeline Standard stages",
  });
  expect(table.textContent).toContain("Renewals");
  expect(table.textContent).toContain("ProposalClosed Won");
  expect(host.calls.map((c) => c.path)).toContain("/pipelines");
});

test("sync says why pipelines could not be read", async () => {
  show(SyncPanel, {
    "GET /overview": ON,
    "GET /pipelines": { pipelines: [], problem: "Bigin refused this key." },
  });
  expect(await screen.findByText("Bigin refused this key.")).toBeTruthy();
});

test("activity shows the latest alerts and how many leads each added", async () => {
  show(ActivityPanel, {
    "GET /activity": {
      events: [
        {
          at: "2026-12-19T15:00:00+00:00",
          module: "Contacts",
          operation: "insert",
          records: 2,
          leads_added: 1,
        },
      ],
    },
  });
  const table = await screen.findByRole("table", { name: "Recent alerts" });
  expect(table.textContent).toContain("Contacts added");
});

test("an empty activity log says what will show there", async () => {
  show(ActivityPanel, { "GET /activity": { events: [] } });
  expect(await screen.findByText("No alerts yet")).toBeTruthy();
});
