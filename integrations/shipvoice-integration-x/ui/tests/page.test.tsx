import "@testing-library/jest-dom/vitest";
import {
  cleanup,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import {
  fakeHost,
  sampleConnection,
  WithHost,
  type FakeHostOptions,
} from "@shipvoice/sdk-ui/testing";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import ui, {
  X,
  type Post,
  type XAccount,
  type XActions,
  type XThread,
} from "../src/index.js";
import { DEFAULT_POSTING, postingTo } from "../src/marketing-config.js";

const NOW = new Date().toISOString();
const ACCOUNT: XAccount = {
  connection_id: "conn_1",
  username: "example",
  state: "active",
  problem: null,
  monthly_cap_usd: 20,
  spent_this_month_usd: 1.5,
};
const POST: Post = {
  id: "post_1",
  handle: "example",
  status: "pending",
  body: "What we shipped this week.",
  sources: [],
  scheduled_for: NOW,
  posted_at: null,
  url: null,
  cost_usd: null,
  metrics: null,
  replies: [],
  problem: null,
  review_id: "draft_1",
};
const THREAD: XThread = {
  id: "t1",
  contact_id: "c1",
  name: "Sam",
  handle: "sam",
  kind: "dm",
  last_at: NOW,
  messages: [{ id: "m1", at: NOW, direction: "in", body: "Hello" }],
};

const api = {
  account: vi.fn<XActions["account"]>(),
  setSpending: vi.fn<XActions["setSpending"]>(),
  setMarketing: vi.fn<XActions["setMarketing"]>(),
  disconnect: vi.fn<XActions["disconnect"]>(),
  posts: vi.fn<XActions["posts"]>(),
  tagged: vi.fn<XActions["tagged"]>(),
  takeOff: vi.fn<XActions["takeOff"]>(),
  setImage: vi.fn<XActions["setImage"]>(),
  threads: vi.fn<XActions["threads"]>(),
  send: vi.fn<XActions["send"]>(),
  drafts: vi.fn<XActions["drafts"]>(),
  approve: vi.fn<XActions["approve"]>(),
  reject: vi.fn<XActions["reject"]>(),
};

function draw(options: FakeHostOptions = {}) {
  const host = fakeHost({
    connection: { ...sampleConnection, name: "@example" },
    actions: { x: api },
    ...options,
  });
  render(
    <WithHost host={host}>
      <X />
    </WithHost>,
  );
  return host;
}

beforeEach(() => {
  vi.resetAllMocks();
  api.account.mockResolvedValue({ account: ACCOUNT, aiOn: true });
  api.posts.mockResolvedValue([POST]);
  api.tagged.mockResolvedValue([]);
  api.drafts.mockResolvedValue([]);
  api.threads.mockResolvedValue([THREAD]);
});
afterEach(cleanup);

describe("X's page", () => {
  it("draws the whole page", () => {
    expect(ui.id).toBe("x");
    expect(ui.Page).toBe(X);
  });

  it("offers to connect, with no tabs, before an account is signed in", async () => {
    const reconnect = vi.fn();
    draw({ connection: null, reconnect });
    expect(screen.queryByRole("tab")).not.toBeInTheDocument();
    await userEvent.click(
      screen.getAllByRole("button", { name: "Connect X account" })[0]!,
    );
    expect(reconnect).toHaveBeenCalledOnce();
  });

  it("approves a post that waits for a person", async () => {
    api.approve.mockResolvedValue({
      id: "draft_1",
      kind: "x_post",
      status: "sent",
      proposed: "",
    });
    draw();
    await userEvent.click(
      await screen.findByRole("button", { name: "Approve" }),
    );
    expect(api.approve).toHaveBeenCalledWith("draft_1");
    expect(await screen.findByText("Scheduled")).toBeVisible();
  });

  it("shows a post to someone who cannot decide it, with nothing to press", async () => {
    draw({ canAnswer: false });
    expect(await screen.findByText("Needs review")).toBeVisible();
    expect(
      screen.queryByRole("button", { name: "Approve" }),
    ).not.toBeInTheDocument();
  });

  it("says why X did not take a message, and tells the console", async () => {
    api.send.mockResolvedValue({
      sent: false,
      reason: "The sign-in has ended.",
    });
    const connectionChanged = vi.fn();
    const host = draw({ connectionChanged });
    await userEvent.click(screen.getByRole("tab", { name: "Inbox" }));
    await userEvent.type(
      await screen.findByLabelText("Write a reply to Sam"),
      "Hi",
    );
    await userEvent.click(screen.getByRole("button", { name: "Send reply" }));
    await waitFor(() => expect(connectionChanged).toHaveBeenCalledOnce());
    expect(host.toasts).toEqual([
      { kind: "error", message: "Not sent", detail: "The sign-in has ended." },
    ]);
  });

  it("disconnects only after you confirm", async () => {
    const connectionChanged = vi.fn();
    draw({ connectionChanged });
    await userEvent.click(screen.getByRole("button", { name: /@example/ }));
    await userEvent.click(
      await screen.findByRole("menuitem", { name: "Disconnect account" }),
    );
    expect(api.disconnect).not.toHaveBeenCalled();
    const ask = await screen.findByRole("alertdialog");
    await userEvent.click(
      within(ask).getByRole("button", { name: "Disconnect account" }),
    );
    await waitFor(() => expect(connectionChanged).toHaveBeenCalledOnce());
    expect(api.disconnect).toHaveBeenCalledWith("conn_1");
  });
});

describe("The posting brief", () => {
  it("keeps nothing while it is off or has no brief", () => {
    expect(postingTo(DEFAULT_POSTING)).toBeNull();
    expect(
      postingTo({ ...DEFAULT_POSTING, on: true, brief: "   " }),
    ).toBeNull();
  });
});
