import "@testing-library/jest-dom/vitest";
import { cleanup, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { HostActions } from "@shipvoice/sdk-ui";
import { fakeHost, WithHost } from "@shipvoice/sdk-ui/testing";
import { afterEach, describe, expect, it, vi } from "vitest";

import ui, { ConnectDiscord } from "../src/index.js";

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
      <ConnectDiscord open onOpenChange={vi.fn()} onConnected={onConnected} />
    </WithHost>,
  );
  return onConnected;
}

it("has Alerts and Deliveries, and a dialog of its own to connect", () => {
  expect(ui.tabs?.map((t) => t.label)).toEqual(["Alerts", "Deliveries"]);
  expect(ui.Connect).toBe(ConnectDiscord);
});

it("connects with a pasted webhook URL, and says why when it is refused", async () => {
  const done = openDialog();
  expect(screen.getByText(/Connected for Example Dental only/)).toBeVisible();
  const connect = screen.getByRole("button", { name: "Connect" });
  expect(connect).toBeDisabled();
  const url = "https://discord.com/api/webhooks/1/token-abcd";
  await userEvent.type(screen.getByLabelText("Webhook URL"), url);
  api.connect.mockRejectedValueOnce(
    Object.assign(new Error("Discord does not know this webhook."), {
      status: 422,
    }),
  );
  await userEvent.click(connect);
  expect(await screen.findByRole("alert")).toHaveTextContent(
    "Discord does not know this webhook.",
  );
  expect(done).not.toHaveBeenCalled();
  api.connect.mockResolvedValueOnce({ name: "Alerts" });
  await userEvent.click(connect);
  await waitFor(() => expect(done).toHaveBeenCalledOnce());
  expect(api.connect).toHaveBeenLastCalledWith("discord", { url });
});
