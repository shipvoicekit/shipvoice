/**
 * What the page asks its host for to keep the connection itself: the API key,
 * the last read, and what agents can do with it. Without it (a page run on its
 * own, with the key in the environment) there are only the tabs.
 */
import type { ProvidedTool } from "@shipvoice/sdk-ui";

import type { InstantlyCampaign } from "./pro.js";

declare module "@shipvoice/sdk-ui" {
  interface HostActions {
    /** The project's Instantly account. */
    instantly?: InstantlyActions;
  }
}

export interface InstantlyAccount {
  connected: boolean;
  /** Why the last read or test failed, in words to show. */
  problem: string | null;
  last_sync_at: string | null;
  /** The last four characters of the saved key. */
  key_last4: string | null;
  /** How many sending mailboxes the workspace has. */
  mailboxes: readonly unknown[];
}

export interface InstantlyTest {
  ok: boolean;
  message: string;
  mailboxes: number | null;
}

export interface InstantlyActions {
  read: () => Promise<InstantlyAccount>;
  tools: () => Promise<ProvidedTool[]>;
  campaigns: () => Promise<InstantlyCampaign[]>;
  sync: () => Promise<InstantlyAccount>;
  test: (key: string) => Promise<InstantlyTest>;
  saveKey: (key: string) => Promise<InstantlyAccount>;
  disconnect: () => Promise<void>;
}
