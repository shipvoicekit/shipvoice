import "@testing-library/jest-dom/vitest";
import { cleanup, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { HostActions } from "@shipvoice/sdk-ui";
import { fakeHost, WithHost } from "@shipvoice/sdk-ui/testing";
import { afterEach, describe, expect, it, vi } from "vitest";

import ui, { ConnectTeams } from "../src/index.js";

type Alerts = NonNullable<HostActions["alerts"]>;
const api = {
  posting: vi.fn<Alerts["posting"]>(),
  turn: vi.fn<Alerts["turn"]>(),
  connect: vi.fn<Alerts["connect"]>(),
};
afterEach(() => {
  cleanup();
  vi.resetAllMocks();
});

function openDialog() {
  const onConnected = vi.fn();
  render(
    <WithHost
      host={fakeHost({
        actions: { alerts: api },
        project: { id: "p1", name: "Example Dental" },
      })}
    >
      <ConnectTeams open onOpenChange={vi.fn()} onConnected={onConnected} />
    </WithHost>,
  );
  return onConnected;
}

it("has Alerts and Deliveries, and a dialog of its own to connect", () => {
  expect(ui.tabs?.map((t) => t.label)).toEqual(["Alerts", "Deliveries"]);
  expect(ui.Connect).toBe(ConnectTeams);
});

it("connects with the workflow's URL and the channel's name", async () => {
  const done = openDialog();
  const url = "https://example.logic.azure.com/workflows/1";
  await userEvent.type(screen.getByLabelText("Webhook URL"), url);
  await userEvent.type(screen.getByLabelText("Channel name"), "Ops alerts");
  api.connect.mockResolvedValueOnce({ name: "Ops alerts" });
  await userEvent.click(screen.getByRole("button", { name: "Connect" }));
  await waitFor(() => expect(done).toHaveBeenCalledOnce());
  expect(api.connect).toHaveBeenCalledWith("teams", {
    url,
    name: "Ops alerts",
  });
});
