/**
 * What this page asks its host for: one X account's posts, conversations,
 * drafts, spending and posting brief. Nothing goes out on X from the page
 * itself; the host sends what a person approves.
 */
import type { Media } from "@shipvoice/sdk-ui";

declare module "@shipvoice/sdk-ui" {
  interface HostActions {
    /** The project's X account. */
    x?: XActions;
  }
}

/** When and how often the account posts, and from what brief. */
export type XMarketing = {
  brief: string;
  /** 0 is Monday. */
  days: number[];
  /** 'HH:MM' on the client's clock. */
  times: string[];
  max_per_day: number;
  links: boolean;
};

export type XAccount = {
  connection_id: string;
  /** Without the at sign. */
  username: string | null;
  /** 'refused' when X cannot send events to the host. */
  state: string;
  problem: string | null;
  paused?: boolean;
  /** Null for no cap. */
  monthly_cap_usd: number | null;
  spent_this_month_usd: number;
  marketing?: XMarketing | null;
};

/** A reply or message that waits for a person. */
export type XDraft = {
  id: string;
  /** 'x_dm' or 'x_reply'. */
  kind: string;
  status: string;
  proposed: string;
  final_body?: string | null;
  decided_at?: string | null;
  agent_name?: string | null;
  contact_id?: string | null;
  thread_id?: string | null;
};

export type XThreadKind = "dm" | "mention" | "reply";

export type XThreadMessage = {
  id: string;
  at: string;
  /** "in" is the person; "out" is the account, by the agent or the team. */
  direction: "in" | "out";
  body: string;
  /** Who wrote an outbound message: a person on the team; none for the agent. */
  by?: string | null;
  /** Why X would not take it, when it did not go out. */
  problem?: string | null;
};

/**
 * The post a public thread sits under: their post that tagged the account,
 * or the account's own post they replied to. A DM has none.
 */
export type XThreadPost = {
  /** The same id as the thread's first message when that message is this post. */
  id: string;
  /** Without the at sign. */
  handle: string;
  name?: string | null;
  body: string;
  posted_at: string;
  url: string | null;
  /** True when it is the account's own post. */
  ours: boolean;
  image?: { url: string; alt?: string | null } | null;
};

export type XThread = {
  /** The conversation: one person has a DM and a public one apart. */
  id: string;
  contact_id: string;
  name: string | null;
  /** Without the at sign. */
  handle: string;
  avatar?: string | null;
  kind: XThreadKind;
  last_at: string;
  messages: XThreadMessage[];
  /** A public thread's post (mention or reply); null or absent for a DM. */
  about?: XThreadPost | null;
  /** The agent's draft that waits for a person, as a Review action. */
  draft?: { id: string; kind: string; body: string } | null;
  /** A person on the team answering it; the agent waits until they hand back. */
  held_by?: string | null;
};

export type XMessageSent = {
  sent: boolean;
  /** Why it did not go out, in X's rules or words. */
  reason?: string | null;
  /** The conversation as it stands after the send. */
  thread?: XThread | null;
};

export type XTaggedPost = {
  id: string;
  /** The person's thread in the Inbox. */
  contact_id: string;
  name: string | null;
  /** Without the at sign. */
  handle: string;
  avatar?: string | null;
  body: string;
  posted_at: string;
  /** The post on X. */
  url: string | null;
  /** The post's first image, as X serves it; null when it has none. */
  image?: { url: string; alt: string | null } | null;
};

export type PostStatus =
  | "draft"
  | "pending"
  | "scheduled"
  | "posted"
  | "failed"
  | "rejected";

export type PostReply = {
  contact_id: string;
  name: string | null;
  handle: string;
  body: string;
  at: string;
};

export type Post = {
  id: string;
  /** The X account it posts from, without the at sign. */
  handle: string;
  status: PostStatus;
  body: string;
  /** The Knowledge items it was drafted from. */
  sources: { id: string; name: string }[];
  /** The one image or GIF it carries. */
  media?: Media | null;
  scheduled_for: string | null;
  posted_at: string | null;
  /** The post on X, once posted. */
  url: string | null;
  /** What X charged for it, in USD; null before it posts. */
  cost_usd: number | null;
  /** As X reports them; null before it posts or when X shares none. */
  metrics: {
    likes: number;
    replies: number;
    reposts: number;
    impressions: number | null;
  } | null;
  replies: PostReply[];
  /** Why it failed or was turned down, in a line. */
  problem: string | null;
  /** The Review item while it waits for a person. */
  review_id: string | null;
};

export interface XActions {
  /** The account's settings, and whether AI drafting is on for whoever connected it. */
  account: (
    connectionId: string,
  ) => Promise<{ account: XAccount | null; aiOn: boolean | null }>;
  setSpending: (
    connectionId: string,
    monthlyCapUsd: number | null,
    paused?: boolean,
  ) => Promise<XAccount>;
  setMarketing: (
    connectionId: string,
    marketing: XMarketing | null,
  ) => Promise<XAccount>;
  disconnect: (connectionId: string) => Promise<void>;
  /** The account's own posts whose time falls in [from, to). */
  posts: (connectionId: string, from: string, to: string) => Promise<Post[]>;
  /** Posts by others that tag the account, newest first. */
  tagged: (connectionId: string) => Promise<XTaggedPost[]>;
  takeOff: (postId: string) => Promise<Post>;
  /** Changes the image a post carries; null takes it off. */
  setImage: (postId: string, mediaId: string | null) => Promise<Media | null>;
  threads: (connectionId: string) => Promise<XThread[]>;
  send: (
    connectionId: string,
    threadId: string,
    body: string,
  ) => Promise<XMessageSent>;
  /** The drafts that wait on this account's conversations. */
  drafts: (connectionId: string) => Promise<XDraft[]>;
  /** Sends a draft as it is, or the person's edit of it. */
  approve: (draftId: string, body?: string) => Promise<XDraft>;
  /** Sends nothing; the next draft is written with the reason in view. */
  reject: (draftId: string, reason: string) => Promise<void>;
  /** Opens where the person turns AI drafting on; absent when they have none. */
  openAi?: () => void;
}
