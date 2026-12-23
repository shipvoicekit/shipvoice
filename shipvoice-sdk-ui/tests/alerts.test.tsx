import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";

import type { HostActions } from "../src/actions.js";
import { alertTabs } from "../src/alerts.js";
import { fakeHost, sampleConnection, WithHost } from "../src/testing.js";

type Alerts = NonNullable<HostActions["alerts"]>;

const ALERT = {
  id: "r1",
  name: "Calls are failing",
  when: "Above 3 calls in an hour, every agent",
  last_fired_at: "2026-12-16T09:00:00Z",
  on: true,
};
const SENT = {
  at: "2026-12-16T09:30:00Z",
  alert: "Calls are failing",
  kind: "resolved" as const,
  delivered: false,
  error: "Teams answered 403",
};
const [alertsTab, deliveriesTab] = alertTabs("teams", "Teams");

function draw(Panel: (typeof alertsTab & object)["Panel"], over: Partial<Alerts> = {}) {
  const alerts: Alerts = {
    posting: vi.fn(async () => ({ alerts: [ALERT], deliveries: [SENT] })),
    turn: vi.fn(async () => undefined),
    connect: vi.fn(),
    ...over,
  };
  const host = fakeHost({
    actions: { alerts },
    connection: { ...sampleConnection, name: "Ops alerts" },
    timeZone: "UTC",
  });
  render(
    <WithHost host={host}>
      <Panel />
    </WithHost>,
  );
  return { alerts, host };
}
afterEach(cleanup);

it("lists the alerts that post to the channel, and turns one off", async () => {
  const { alerts } = draw(alertsTab!.Panel);
  await screen.findByText("Alerts that post to Ops alerts");
  expect(alerts.posting).toHaveBeenCalledWith("teams");
  const on = screen.getByRole("switch", { name: "Calls are failing on" });
  fireEvent.click(on);
  await waitFor(() => expect(on.getAttribute("aria-checked")).toBe("false"));
  expect(alerts.turn).toHaveBeenCalledWith("r1", false);
});

it("leaves an alert as it was when the host refuses, and says why", async () => {
  const refused = Object.assign(new Error("Only a builder may change this."), { status: 403 });
  const { host } = draw(alertsTab!.Panel, { turn: vi.fn(async () => Promise.reject(refused)) });
  const on = await screen.findByRole("switch", { name: "Calls are failing on" });
  fireEvent.click(on);
  await waitFor(() =>
    expect(host.toasts).toEqual([{ kind: "error", message: "Only a builder may change this." }]),
  );
  expect(on.getAttribute("aria-checked")).toBe("true");
});

it("says so when no alert posts here yet", async () => {
  draw(alertsTab!.Panel, { posting: async () => ({ alerts: [], deliveries: [] }) });
  await screen.findByText(/No alert posts here yet\. Add Teams as a recipient/);
});

it("shows each message, and why one did not arrive", async () => {
  draw(deliveriesTab!.Panel);
  const row = (await screen.findByText("All clear")).closest("tr")!;
  within(row).getByText("Not delivered");
  within(row).getByText("Teams answered 403");
  within(row).getByText("Dec 16, 9:30 AM");
});
