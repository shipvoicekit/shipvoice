import "@testing-library/jest-dom/vitest";
import { cleanup, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { HostActions } from "@shipvoice/sdk-ui";
import { fakeHost, WithHost } from "@shipvoice/sdk-ui/testing";
import type { ComponentType } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import ui, {
  KnowledgePanel,
  TryPanel,
  type NotionActions,
  type NotionItem,
  type NotionSource,
  type NotionSync,
} from "../src/index.js";

const api = {
  read: vi.fn<NotionActions["read"]>(),
  browse: vi.fn<NotionActions["browse"]>(),
  add: vi.fn<NotionActions["add"]>(),
  change: vi.fn<NotionActions["change"]>(),
  remove: vi.fn<NotionActions["remove"]>(),
  syncNow: vi.fn<NotionActions["syncNow"]>(),
  try: vi.fn<NotionActions["try"]>(),
};
const draw = (Panel: ComponentType, actions: HostActions = { notion: api }) =>
  render(
    <WithHost host={fakeHost({ actions })}>
      <Panel />
    </WithHost>,
  );

const HANDBOOK: NotionItem = {
  id: "h1",
  kind: "page",
  title: "Front desk handbook",
  path: "Teamspace Home",
  children: null,
  properties: [],
};
const PARKING: NotionItem = {
  ...HANDBOOK,
  id: "p1",
  title: "Parking",
  children: 0,
};

const EMPTY: NotionSync = {
  sources: [],
  last_synced_at: null,
  next_sync_at: null,
  folder: null,
  agents: [],
};

/** The Knowledge tab with its picker open, for a client that syncs these pages. */
async function picker(have: NotionSource[] = []) {
  api.read.mockResolvedValue({ ...EMPTY, sources: have });
  draw(KnowledgePanel);
  await userEvent.click(
    await screen.findByRole("button", { name: "Add pages" }),
  );
}

const LEADS: NotionSource = {
  id: "d1",
  kind: "database",
  title: "Leads",
  path: "",
  subpages: false,
  rows: null,
  writes: false,
  pages: 3,
  synced_at: null,
  state: "synced",
  issues: [],
};

afterEach(cleanup);
beforeEach(() => {
  for (const f of Object.values(api)) f.mockReset();
  api.browse.mockImplementation(async (under) =>
    under === "h1" ? [PARKING] : [HANDBOOK],
  );
  api.add.mockResolvedValue(EMPTY);
});

describe("Add pages from Notion", () => {
  it("opens on a search, since Notion lists nothing without one", async () => {
    await picker();
    expect(
      screen.getByText(
        "Search for a page or database by name, or paste its link from Notion.",
      ),
    ).toBeInTheDocument();
    expect(api.browse).not.toHaveBeenCalled();
  });

  it("finds a page by what is typed or pasted, and opens it to its subpages", async () => {
    await picker();
    await userEvent.type(
      screen.getByRole("textbox", { name: "Search pages" }),
      "handbook",
    );
    expect(
      await screen.findByRole("checkbox", { name: "Front desk handbook" }),
    ).toBeInTheDocument();
    expect(api.browse).toHaveBeenLastCalledWith(null, "handbook");

    await userEvent.click(
      screen.getByRole("button", { name: "Open Front desk handbook" }),
    );
    expect(
      await screen.findByRole("checkbox", { name: "Parking" }),
    ).toBeInTheDocument();
    expect(api.browse).toHaveBeenLastCalledWith("h1", "");
    expect(
      screen.getByRole("navigation", { name: "Where you are" }),
    ).toHaveTextContent("Front desk handbook");
  });

  it("adds the picked page with its subpages", async () => {
    await picker();
    await userEvent.type(
      screen.getByRole("textbox", { name: "Search pages" }),
      "handbook",
    );
    await userEvent.click(
      await screen.findByRole("checkbox", { name: "Front desk handbook" }),
    );
    await userEvent.click(screen.getByRole("button", { name: "Add 1" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(api.add).toHaveBeenCalledWith([
      { id: "h1", subpages: true, rows: null },
    ]);
  });

  it("marks a page that already syncs and does not pick it again", async () => {
    await picker([
      { ...LEADS, id: "h1", kind: "page", title: "Front desk handbook" },
    ]);
    await userEvent.type(
      screen.getByRole("textbox", { name: "Search pages" }),
      "handbook",
    );
    expect(
      await screen.findByRole("checkbox", { name: "Front desk handbook" }),
    ).toBeDisabled();
    expect(screen.getByText("Syncing already")).toBeInTheDocument();
  });
});

describe("Try it", () => {
  it("shows what an agent would find, and says how much fell outside the picks", async () => {
    api.try.mockResolvedValue({
      results: [
        {
          page_id: "p1",
          title: "Parking",
          path: "Front desk handbook",
          snippet: "Spots 4 to 9",
        },
      ],
      left_out: 1,
    });
    draw(TryPanel);
    await userEvent.type(
      screen.getByRole("textbox", { name: "Question" }),
      "where to park",
    );
    await userEvent.click(screen.getByRole("button", { name: "Search" }));
    expect(await screen.findByText("Parking")).toBeInTheDocument();
    expect(
      screen.getByText(/1 match outside the picked pages was left out/),
    ).toBeInTheDocument();
    expect(api.try).toHaveBeenCalledWith("where to park");
  });
});

describe("Where agents add rows", () => {
  it("sets a database to take the rows agents add, and marks it", async () => {
    api.read.mockResolvedValue({ ...EMPTY, sources: [LEADS] });
    api.change.mockResolvedValue({
      ...EMPTY,
      sources: [{ ...LEADS, writes: true }],
    });
    draw(KnowledgePanel);
    await userEvent.click(
      await screen.findByRole("button", { name: "Leads actions" }),
    );
    await userEvent.click(
      screen.getByRole("menuitem", { name: "Add new rows here" }),
    );
    expect(api.change).toHaveBeenCalledWith("d1", { writes: true });
    expect(await screen.findByText("Takes new rows")).toBeInTheDocument();
  });
});

it("puts Knowledge and Try it on the page, and a word on guests under the account", () => {
  expect(ui.tabs?.map((tab) => tab.id)).toEqual(["knowledge", "try"]);
  draw(ui.Account!);
  expect(
    screen.getByText("Sign in as a guest who sees only these pages"),
  ).toBeInTheDocument();
});

it("says where Notion syncs when no host keeps Knowledge", () => {
  draw(KnowledgePanel, {});
  expect(
    screen.getByText(/syncs into Knowledge inside ShipVoice Pro/),
  ).toBeInTheDocument();
});
