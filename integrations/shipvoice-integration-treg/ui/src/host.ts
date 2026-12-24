/**
 * What this page asks its host for: a client's own Treg team token, the
 * limits on what it may spend, and the record of every call it paid for.
 */
declare module "@shipvoice/sdk-ui" {
  interface HostActions {
    /** The project's Treg account. */
    treg?: TregActions;
  }
}

/** What may spend the client's Treg balance. */
export type TregUse = "find_people" | "x_lookup" | "shipvoice_ai";

export type TregUseSpend = {
  use: TregUse;
  calls: number;
  today_usd: number;
  month_usd: number;
};

export type TregSettings = {
  /** The most one call may cost, in US dollars. */
  per_call_cap_usd: number;
  /** Spend stops for the day at this, in US dollars; null for no daily cap. */
  daily_cap_usd: number | null;
  uses: Record<TregUse, boolean>;
};

/** Find people's three searches, each with the Treg tool behind it. */
export type TregSearchMode = "like" | "company" | "posts";

export type TregState = {
  connected: boolean;
  /** Why the last check failed, in Treg's words; null when it passed. */
  problem: string | null;
  token_last4: string | null;
  /** The balance Treg reports; null when it could not be read. */
  balance_usd: number | null;
  balance_at: string | null;
  spent_today_usd: number;
  spent_month_usd: number;
  by_use: TregUseSpend[];
  settings: TregSettings;
  searches: Record<TregSearchMode, string | null>;
  /** The catalog tools turned on for this client; nothing calls a tool that is off. */
  enabled_tools: string[];
};

export type TregCall = {
  id: string;
  at: string;
  use: TregUse;
  /** The Treg tool id, such as treg.people.search. */
  tool: string;
  /** The provider that answered, as Treg names it. */
  served_by: string | null;
  found: boolean;
  cost_usd: number;
  /** A person's name, ShipVoice AI, or an agent's name. */
  asked_by: string;
};

/** One tool in Treg's catalog. */
export type TregTool = {
  id: string;
  name: string;
  provider: string;
  /** The listed price; null when it varies by what is asked. */
  price_usd: number | null;
  /** What the price is per, such as call, result or hit. */
  per: string;
  summary: string;
  /** Treg's category, such as People and contacts or Social. */
  category: string;
};

/** One page of Treg's catalog: every tool when nothing is asked, else the matches. */
export type TregCatalogPage = {
  tools: TregTool[];
  /** How many tools match in all, across every page. */
  total: number;
  /** Every category, with how many tools each has. */
  categories: { name: string; count: number }[];
};

export type TregTest = { ok: boolean; message: string; tools: number | null };

export interface TregActions {
  read: () => Promise<TregState>;
  /** The calls of one use, newest first; null for every use. */
  calls: (use: TregUse | null) => Promise<TregCall[]>;
  /** A page of the catalog: every tool when q is empty, else the matches. Free. */
  catalog: (query: {
    q: string;
    category: string | null;
    offset: number;
  }) => Promise<TregCatalogPage>;
  test: (token: string) => Promise<TregTest>;
  saveToken: (token: string) => Promise<TregState>;
  saveSettings: (settings: TregSettings) => Promise<TregState>;
  setTool: (tool: string, on: boolean) => Promise<TregState>;
  disconnect: () => Promise<void>;
}
