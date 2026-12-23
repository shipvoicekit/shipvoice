/**
 * What this page asks its host for: Notion as a Knowledge source. The team
 * picks pages and databases; the host copies their text into Knowledge and
 * keeps it fresh, and an agent reads only inside the same list.
 */
declare module "@shipvoice/sdk-ui" {
  interface HostActions {
    /** Notion's pages in the host's Knowledge. */
    notion?: NotionActions;
  }
}

/** A page comes with its subpages; a database with its rows. */
export type NotionKind = "page" | "database";

/** Only the rows of a database whose one property holds one value. */
export type NotionRowFilter = { property: string; value: string };

/** Why one page did not reach Knowledge. */
export type NotionProblem = "too_big" | "no_access";

export type NotionIssue = {
  page_id: string;
  title: string;
  /** Where it sits in Notion, parent first. */
  path: string;
  problem: NotionProblem;
};

/** One page or database the agency picked. */
export type NotionSource = {
  id: string;
  kind: NotionKind;
  title: string;
  path: string;
  /** A page: whether its subpages come with it. */
  subpages: boolean;
  /** A database: only these rows, or every row. */
  rows: NotionRowFilter | null;
  /** A database: agents add their new rows here. One at a time. */
  writes: boolean;
  /** Pages copied into Knowledge from this source. */
  pages: number;
  synced_at: string | null;
  state: "synced" | "syncing" | "waiting";
  issues: NotionIssue[];
};

export type NotionSync = {
  sources: NotionSource[];
  last_synced_at: string | null;
  next_sync_at: string | null;
  /** The Knowledge folder the pages land in, and the agents that search it. */
  folder: { id: string; name: string } | null;
  agents: { id: string; name: string }[];
};

/** A page or database in the picker, as the signed-in person sees it. */
export type NotionItem = {
  id: string;
  kind: NotionKind;
  title: string;
  path: string;
  /** Pages under it, for a page; rows, for a database. Null when not known. */
  children: number | null;
  /** A database's properties a row filter can use, each with its values. */
  properties: { name: string; values: string[] }[];
};

export type NotionPick = {
  id: string;
  subpages: boolean;
  rows: NotionRowFilter | null;
};

/** What a search through Notion found, and how much fell outside the list. */
export type NotionTry = {
  results: { page_id: string; title: string; path: string; snippet: string }[];
  /** Matches outside the picked pages, dropped before an agent sees them. */
  left_out: number;
};

export interface NotionActions {
  read: () => Promise<NotionSync>;
  /** The subpages under one page, or what a search finds; a pasted link or page id finds that page. */
  browse: (under: string | null, query: string) => Promise<NotionItem[]>;
  add: (picks: NotionPick[]) => Promise<NotionSync>;
  change: (
    sourceId: string,
    change: {
      subpages?: boolean;
      rows?: NotionRowFilter | null;
      writes?: boolean;
    },
  ) => Promise<NotionSync>;
  /** Stops syncing a source, and deletes its copy from Knowledge. */
  remove: (sourceId: string) => Promise<NotionSync>;
  syncNow: () => Promise<NotionSync>;
  /** Searches Notion as an agent would: only inside the picked pages. */
  try: (question: string) => Promise<NotionTry>;
}
