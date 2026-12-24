import { fireEvent, render, screen } from "@testing-library/react";
import { WithHost, fakeHost } from "@shipvoice/sdk-ui/testing";
import { beforeEach, vi } from "vitest";

import instantly, {
  Instantly,
  type InstantlyAccount,
  type InstantlyActions,
} from "../src";

const OFF: InstantlyAccount = {
  connected: false,
  problem: null,
  last_sync_at: null,
  key_last4: null,
  mailboxes: [],
};
const ON: InstantlyAccount = { ...OFF, connected: true, key_last4: "abcd" };

const api = {
  read: vi.fn<InstantlyActions["read"]>(),
  tools: vi.fn<InstantlyActions["tools"]>(),
  campaigns: vi.fn<InstantlyActions["campaigns"]>(),
  sync: vi.fn<InstantlyActions["sync"]>(),
  test: vi.fn<InstantlyActions["test"]>(),
  saveKey: vi.fn<InstantlyActions["saveKey"]>(),
  disconnect: vi.fn<InstantlyActions["disconnect"]>(),
};

function page() {
  const host = fakeHost({
    connection: null,
    actions: { instantly: api },
    responses: { "GET /mailboxes": [], "GET /campaigns": [] },
  });
  render(
    <WithHost host={host}>
      <Instantly />
    </WithHost>,
  );
  return host;
}

beforeEach(() => {
  vi.resetAllMocks();
  api.read.mockResolvedValue(ON);
  api.tools.mockResolvedValue([]);
  api.campaigns.mockResolvedValue([]);
});

test("Instantly draws its whole page", () => {
  expect(instantly.Page).toBe(Instantly);
});

test("a key is tested, then saved, and the page is connected", async () => {
  api.read.mockResolvedValue(OFF);
  api.test.mockResolvedValue({ ok: true, message: "", mailboxes: 4 });
  api.saveKey.mockResolvedValue(ON);
  page();
  fireEvent.click(
    await screen.findByRole("button", { name: "Connect Instantly" }),
  );
  fireEvent.change(await screen.findByLabelText("API key"), {
    target: { value: " key-1 " },
  });
  fireEvent.click(screen.getByRole("button", { name: "Test" }));
  await screen.findByText(
    "Instantly took it. The workspace has 4 sending mailboxes.",
  );
  expect(api.saveKey).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "Save" }));
  await screen.findByText("Connected");
  expect(api.saveKey).toHaveBeenCalledWith("key-1");
});

test("Sync now reads it again, and a failure says why", async () => {
  api.sync.mockResolvedValue(ON);
  const host = page();
  const sync = await screen.findByRole("button", { name: "Sync now" });
  fireEvent.click(sync);
  await vi.waitFor(() =>
    expect(host.toasts).toEqual([
      { kind: "success", message: "Instantly was read." },
    ]),
  );
  api.sync.mockRejectedValue(new Error("Instantly refused the key."));
  fireEvent.click(sync);
  await screen.findByText("Instantly refused the key.");
});
