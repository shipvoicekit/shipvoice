/**
 * The only data the blocks need. `GET /queue` of shipvoice.queue answers with it as is;
 * map any other system to it. Every time is ISO 8601.
 */
export interface QueueSnapshot {
  queue: { id: string; name: string };
  /** The server's clock, so a wait is right even when the browser's clock is not. */
  now: string;
  /** Callers the agent talks to at once. */
  seats: { inUse: number; max: number };
  /** Everyone still waiting: for a seat, or for a teammate to pick up. */
  callers: WaitingCaller[];
  /** Callers who asked to be called back, next in line first. */
  callbacks?: Callback[];
  /** Left out, or null, when the queue never closes. */
  hours?: QueueHours | null;
  /** Everyone being talked to. */
  active: ActiveCall[];
  people: Teammate[];
  /** Oldest first, for the chart. */
  history: HistoryPoint[];
  /** What the server runs with. The Settings block shows it. */
  settings?: QueueSettings;
}

export interface WaitingCaller {
  id: string;
  name?: string;
  number: string;
  /** Waiting for a seat with the AI, or for a teammate. */
  stage: "ai" | "person";
  waitingSince: string;
  /** From 1, within its stage. */
  position: number;
  /** The teammate whose phone rings for this caller. */
  ringing?: { personId: string };
}

export interface Callback {
  id: string;
  /** The call they booked it on. */
  callId: string;
  name?: string;
  /** The number it rings: the caller's own, or one they keyed in. */
  number: string;
  /** "pending" waits for a seat, or for opening when the queue is closed. */
  state: "pending" | "dialing";
  /** When the caller first called: a callback keeps that place in line. */
  waitingSince: string;
  /** Rings so far. */
  tries: number;
}

/** Times of day are "HH:MM" in the queue's own time zone. */
export interface QueueHours {
  open: boolean;
  /** IANA, such as "America/Toronto". */
  timeZone: string;
  /** Empty when closed all day. */
  today: { opens: string; closes: string }[];
  /** When it next opens, or closes when open. Null when that never happens. */
  nextChange: string | null;
}

export interface ActiveCall {
  id: string;
  name?: string;
  number: string;
  with: "ai" | { personId: string };
  since: string;
}

export type PersonStatus = "free" | "ringing" | "on_call" | "away";

export interface Teammate {
  id: string;
  name: string;
  status: PersonStatus;
  since: string;
  /** Who they talk to, or whose call rings. */
  callerId?: string;
}

export interface HistoryPoint {
  at: string;
  waiting: number;
  inUse: number;
}

export interface QueueSettings {
  /** Null for no limit. Left out when the server does not know. */
  maxWaiting?: number | null;
  maxWaitSeconds?: number | null;
  /** Seconds before callers are offered a callback. Null when there are no callbacks. */
  callbackAfterSeconds?: number | null;
  /** The host events go to, never the whole address: it can hold a key. */
  webhookHost: string | null;
  secretSet: boolean;
  livekitReady: boolean;
}
