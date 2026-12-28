import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeAll, describe, expect, it, vi } from "vitest";

import {
  QueuePage,
  QueueProvider,
  QueueSettings,
  QueueWebhooks,
  staticSource,
  useQueue,
  WaitingList,
  type QueueSource,
} from "../src/index.js";
import { BUSY, EMPTY } from "./snapshot.js";

beforeAll(() => {
  globalThis.ResizeObserver ??= class {
    observe() {}
    unobserve() {}
    disconnect() {}
  };
});
afterEach(cleanup);

const page = (source: QueueSource) =>
  render(
    <QueueProvider source={source}>
      <QueuePage serverUrl="https://example.com/queue-api/" />
    </QueueProvider>,
  );
const openTab = (name: RegExp) => {
  const tab = screen.getByRole("tab", { name });
  fireEvent.mouseDown(tab, { button: 0 });
  fireEvent.click(tab);
};

describe("the overview", () => {
  it("lists who waits, oldest first, and for whom", () => {
    page(staticSource(BUSY));
    const table = screen.getByRole("columnheader", { name: "Waiting for" }).closest("table")!;
    const rows = within(table).getAllByRole("row").slice(1);
    expect(
      rows.map((r) =>
        within(r)
          .getAllByRole("cell")
          .map((c) => c.textContent),
      ),
    ).toEqual([
      ["1", "John Doe+14165550101", "The AI", "3:20"],
      ["2", "+14165550103", "Ana", "0:08"],
      ["3", "+14165550102", "The AI", "0:05"],
    ]);
  });

  it("draws one figure a caller, by who has them", () => {
    page(staticSource(BUSY));
    const list = screen.getByRole("list", { name: "Callers on the line" });
    expect(
      within(list)
        .getAllByRole("button")
        .map((b) => b.getAttribute("aria-label")),
    ).toEqual([
      "+14165550104, Talking to the AI",
      "+14165550105, Talking to the AI",
      "+14165550106, With Kai",
      "+14165550103, Ringing Ana",
      "John Doe, Number 1 in line",
      "+14165550102, Number 2 in line",
    ]);
  });

  it("names the call each teammate has", () => {
    page(staticSource(BUSY));
    expect(screen.getByText("Kai").closest("tr")!.textContent).toBe("Kai+14165550106On a call1:30");
  });

  it("says so when nobody is on the line", () => {
    page(staticSource(EMPTY));
    expect(screen.getByText("No one is waiting.")).toBeTruthy();
    expect(screen.getByText("No teammate has a call.")).toBeTruthy();
    expect(screen.getByText("0 of 2")).toBeTruthy();
  });

  it("keeps the last board on screen when the server goes away", () => {
    page({
      subscribe(onData, onError) {
        onData(BUSY);
        onError(new Error("The queue answered 502."));
        return () => {};
      },
    });
    expect(screen.getByRole("alert").textContent).toContain("502");
    expect(screen.getByText("Offline")).toBeTruthy();
    expect(screen.getAllByText("John Doe").length).toBeGreaterThan(0);
  });
});

describe("the other tabs", () => {
  it("gives the address to paste for what the queue receives", () => {
    page(staticSource(BUSY));
    openTab(/Webhooks/);
    expect(screen.queryByText("URL to paste")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: /POST \/livekit/ }));
    expect(screen.getByText("https://example.com/queue-api/livekit")).toBeTruthy();
  });

  it("copies the address", async () => {
    const writeText = vi.fn().mockResolvedValue(undefined);
    vi.stubGlobal("navigator", { ...navigator, clipboard: { writeText } });
    render(<QueueWebhooks serverUrl="https://example.com" />);
    fireEvent.click(screen.getByRole("button", { name: /POST \/events/ }));
    fireEvent.click(screen.getByRole("button", { name: "Copy" }));
    expect(await screen.findByRole("button", { name: "Copied" })).toBeTruthy();
    expect(writeText).toHaveBeenCalledWith("https://example.com/events");
    vi.unstubAllGlobals();
  });

  it("shows the settings as text, with nothing to change", () => {
    page(staticSource(BUSY));
    openTab(/Settings/);
    const panel = screen.getByRole("tabpanel");
    expect(panel.textContent).toContain("2 calls at once");
    expect(panel.textContent).toContain("10 callers");
    expect(panel.textContent).toContain("10 minutes");
    expect(panel.textContent).toContain("example.com");
    expect(within(panel).queryAllByRole("button")).toEqual([]);
    expect(within(panel).queryAllByRole("textbox")).toEqual([]);
  });

  it("leaves out limits the server does not know, and has no tab without settings", () => {
    const { maxWaiting: _a, maxWaitSeconds: _b, ...known } = BUSY.settings!;
    const { container, unmount } = render(
      <QueueProvider source={staticSource({ ...BUSY, settings: known })}>
        <QueueSettings />
      </QueueProvider>,
    );
    expect(container.textContent).not.toContain("Longest");
    unmount();
    page(staticSource(EMPTY));
    expect(screen.queryByRole("tab", { name: /Settings/ })).toBeNull();
  });
});

it("a block on its own takes more about a caller", () => {
  render(
    <QueueProvider source={staticSource(BUSY)}>
      <WaitingList renderCaller={(c) => <a href={`/crm/${c.id}`}>Open</a>} />
    </QueueProvider>,
  );
  expect(screen.getAllByRole("link").map((a) => a.getAttribute("href"))).toEqual([
    "/crm/w1",
    "/crm/r1",
    "/crm/w2",
  ]);
});

it("useQueue says what is missing", () => {
  const Lost = () => (useQueue(), null);
  vi.spyOn(console, "error").mockImplementation(() => {});
  expect(() => render(<Lost />)).toThrow("QueueProvider");
  vi.restoreAllMocks();
});
