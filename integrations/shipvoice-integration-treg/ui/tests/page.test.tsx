import "@testing-library/jest-dom/vitest";
import {
  cleanup,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { fakeHost, WithHost } from "@shipvoice/sdk-ui/testing";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import ui, { Treg, type TregActions, type TregState } from "../src/index.js";

const STATE: TregState = {
  connected: true,
  problem: null,
  token_last4: "wxyz",
  balance_usd: 12.5,
  balance_at: null,
  spent_today_usd: 0.5,
  spent_month_usd: 3,
  by_use: [
    { use: "find_people", calls: 2, today_usd: 0.5, month_usd: 3 },
    { use: "x_lookup", calls: 0, today_usd: 0, month_usd: 0 },
    { use: "shipvoice_ai", calls: 0, today_usd: 0, month_usd: 0 },
  ],
  settings: {
    per_call_cap_usd: 0.25,
    daily_cap_usd: 5,
    uses: { find_people: true, x_lookup: false, shipvoice_ai: true },
  },
  searches: { like: null, company: null, posts: null },
  enabled_tools: [],
};
const TOOL = {
  id: "example.people.search",
  name: "People search",
  provider: "Example",
  price_usd: 0.01,
  per: "person",
  summary: "People by role and company.",
  category: "People and contacts",
};

const api = {
  read: vi.fn<TregActions["read"]>(),
  calls: vi.fn<TregActions["calls"]>(),
  catalog: vi.fn<TregActions["catalog"]>(),
  test: vi.fn<TregActions["test"]>(),
  saveToken: vi.fn<TregActions["saveToken"]>(),
  saveSettings: vi.fn<TregActions["saveSettings"]>(),
  setTool: vi.fn<TregActions["setTool"]>(),
  disconnect: vi.fn<TregActions["disconnect"]>(),
};

async function draw(tab?: string): Promise<void> {
  const host = fakeHost({
    connection: null,
    project: { id: "p1", name: "Example client" },
    actions: { treg: api },
  });
  render(
    <WithHost host={host}>
      <Treg />
    </WithHost>,
  );
  if (tab) await userEvent.click(screen.getByRole("tab", { name: tab }));
}

// jsdom has none, and a switch measures itself with one.
class NoResize {
  observe() {}
  unobserve() {}
  disconnect() {}
}

beforeEach(() => {
  vi.stubGlobal("ResizeObserver", NoResize);
  vi.resetAllMocks();
  api.read.mockResolvedValue(STATE);
});
afterEach(cleanup);

describe("Treg on one client", () => {
  it("draws the whole page", () => {
    expect(ui.id).toBe("treg");
    expect(ui.Page).toBe(Treg);
  });

  it("shows the balance, and what each use spent, with the ones that are off", async () => {
    await draw();
    expect(await screen.findByText("$12.50")).toBeVisible();
    expect(screen.getByText("of $5.00 a day")).toBeVisible();
    const row = screen.getByRole("row", { name: /X lookup/ });
    expect(within(row).getByText("Off")).toBeVisible();
  });

  it("connects with a token, and says why one was refused", async () => {
    api.read.mockResolvedValue({
      ...STATE,
      connected: false,
      token_last4: null,
    });
    await draw();
    await userEvent.click(
      (await screen.findAllByRole("button", { name: "Connect Treg" }))[0]!,
    );
    api.saveToken.mockRejectedValueOnce(new Error("Treg refused the token."));
    await userEvent.type(screen.getByLabelText("Team token"), "abc");
    await userEvent.click(screen.getByRole("button", { name: "Save token" }));
    expect(await screen.findByText("Treg refused the token.")).toBeVisible();
    api.saveToken.mockResolvedValue(STATE);
    await userEvent.click(screen.getByRole("button", { name: "Save token" }));
    expect(await screen.findByText("Connected")).toBeVisible();
    expect(api.saveToken).toHaveBeenLastCalledWith("abc");
  });

  it("narrows the calls to one use", async () => {
    api.calls.mockResolvedValue([]);
    await draw("Calls");
    expect(await screen.findByText("No calls yet")).toBeVisible();
    await userEvent.click(screen.getByRole("radio", { name: "X lookup" }));
    await waitFor(() => expect(api.calls).toHaveBeenLastCalledWith("x_lookup"));
  });

  it("turns a catalog tool on", async () => {
    api.catalog.mockResolvedValue({
      tools: [TOOL],
      total: 1,
      categories: [{ name: TOOL.category, count: 1 }],
    });
    api.setTool.mockResolvedValue({ ...STATE, enabled_tools: [TOOL.id] });
    await draw("Tools");
    const on = await screen.findByRole("switch", {
      name: "Turn People search on",
    });
    await userEvent.click(on);
    expect(api.setTool).toHaveBeenCalledWith(TOOL.id, true);
    await waitFor(() => expect(on).toBeChecked());
  });

  it("saves the limits, and disconnects only after you confirm", async () => {
    api.saveSettings.mockResolvedValue(STATE);
    await draw("Settings");
    await userEvent.clear(await screen.findByLabelText("Daily cap"));
    await userEvent.click(screen.getByRole("button", { name: "Save changes" }));
    expect(api.saveSettings).toHaveBeenCalledWith({
      ...STATE.settings,
      daily_cap_usd: null,
    });

    await userEvent.click(screen.getByRole("button", { name: "Disconnect" }));
    expect(api.disconnect).not.toHaveBeenCalled();
    const ask = screen.getByRole("alertdialog", { name: "Disconnect Treg?" });
    await userEvent.click(
      within(ask).getByRole("button", { name: "Disconnect" }),
    );
    expect(await screen.findByText("Treg is not connected")).toBeVisible();
  });
});
