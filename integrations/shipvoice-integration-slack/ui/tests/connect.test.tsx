import "@testing-library/jest-dom/vitest";
import { cleanup, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { HostActions } from "@shipvoice/sdk-ui";
import { fakeHost, WithHost } from "@shipvoice/sdk-ui/testing";
import { afterEach, describe, expect, it, vi } from "vitest";

import ui, { ConnectSlack } from "../src/index.js";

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
      <ConnectSlack open onOpenChange={vi.fn()} onConnected={onConnected} />
    </WithHost>,
  );
  return onConnected;
}

it("has Alerts and Deliveries, and a dialog of its own to connect", () => {
  expect(ui.tabs?.map((t) => t.label)).toEqual(["Alerts", "Deliveries"]);
  expect(ui.Connect).toBe(ConnectSlack);
});

describe("connecting Slack", () => {
  it("is one project's own connection, made from the agency's own app", () => {
    openDialog();
    expect(screen.getByRole("dialog", { name: "Slack" })).toBeVisible();
    expect(screen.getByText(/Connected for Example Dental only/)).toBeVisible();
    const manifest = screen.getByLabelText("App manifest");
    expect(manifest).toHaveTextContent("chat:write.public");
    expect(manifest).toHaveTextContent("channels:read");
    expect(
      screen.getByRole("link", { name: /Open Slack apps/ }),
    ).toHaveAttribute("href", "https://api.slack.com/apps?new_app=1");
  });

  it("refuses a token that is not a bot token, before asking Slack", async () => {
    openDialog();
    await userEvent.type(screen.getByLabelText("Bot token"), "xoxp-user-token");
    await userEvent.click(screen.getByRole("button", { name: "Connect" }));
    expect(screen.getByRole("alert")).toHaveTextContent(
      "A bot token starts with xoxb-",
    );
    expect(api.connect).not.toHaveBeenCalled();
  });

  it("connects with a bot token", async () => {
    const done = openDialog();
    api.connect.mockResolvedValueOnce({ name: "Harbor Voice" });
    await userEvent.type(screen.getByLabelText("Bot token"), "xoxb-1-2-abcd");
    await userEvent.click(screen.getByRole("button", { name: "Connect" }));
    await waitFor(() => expect(done).toHaveBeenCalledOnce());
    expect(api.connect).toHaveBeenCalledWith("slack", {
      method: "bot_token",
      token: "xoxb-1-2-abcd",
    });
  });

  it("connects one channel with an incoming webhook instead", async () => {
    openDialog();
    api.connect.mockResolvedValueOnce({ name: "Harbor Voice" });
    await userEvent.click(
      screen.getByRole("radio", { name: "Incoming webhook" }),
    );
    const url = "https://hooks.slack.com/services/T/B/x";
    await userEvent.type(screen.getByLabelText("Webhook URL"), url);
    await userEvent.click(screen.getByRole("button", { name: "Connect" }));
    await waitFor(() =>
      expect(api.connect).toHaveBeenCalledWith("slack", {
        method: "webhook",
        url,
      }),
    );
  });
});
