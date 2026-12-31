import type { Callback, QueueSnapshot } from "../src/index.js";

export const NOW = "2026-12-28T19:30:00.000+00:00";
const ago = (s: number) => new Date(Date.parse(NOW) - s * 1000).toISOString();

export const BUSY: QueueSnapshot = {
  queue: { id: "front-desk", name: "front-desk" },
  now: NOW,
  seats: { inUse: 2, max: 2 },
  callers: [
    { id: "w2", number: "+14165550102", stage: "ai", waitingSince: ago(5), position: 2 },
    {
      id: "w1",
      name: "John Doe",
      number: "+14165550101",
      stage: "ai",
      waitingSince: ago(200),
      position: 1,
    },
    {
      id: "r1",
      number: "+14165550103",
      stage: "person",
      waitingSince: ago(8),
      position: 1,
      ringing: { personId: "ana" },
    },
  ],
  active: [
    { id: "a1", number: "+14165550104", with: "ai", since: ago(60) },
    { id: "a2", number: "+14165550105", with: "ai", since: ago(30) },
    { id: "p1", number: "+14165550106", with: { personId: "kai" }, since: ago(90) },
  ],
  people: [
    { id: "kai", name: "Kai", status: "on_call", since: ago(90), callerId: "p1" },
    { id: "ana", name: "Ana", status: "ringing", since: ago(8), callerId: "r1" },
  ],
  history: [],
  settings: {
    maxWaiting: 10,
    maxWaitSeconds: 600,
    webhookHost: "example.com",
    secretSet: true,
    livekitReady: false,
  },
};

export const EMPTY: QueueSnapshot = {
  ...BUSY,
  seats: { inUse: 0, max: 2 },
  callers: [],
  active: [],
  people: [],
  settings: undefined,
};

const JOHN: Callback = {
  id: "9",
  callId: "c9",
  name: "John Doe",
  number: "+14165550101",
  state: "pending",
  waitingSince: "2026-12-30T23:45:00.000Z",
  tries: 0,
};
const OTHER: Callback = {
  id: "10",
  callId: "c10",
  number: "+14165550109",
  state: "pending",
  waitingSince: "2026-12-31T00:05:00.000Z",
  tries: 0,
};

/** After hours, with two callbacks for opening. */
export const CLOSED: QueueSnapshot = {
  ...EMPTY,
  now: "2026-12-31T00:10:00.000Z",
  hours: {
    open: false,
    timeZone: "America/Toronto",
    today: [{ opens: "09:00", closes: "17:00" }],
    nextChange: "2026-12-31T14:00:00.000Z",
  },
  callbacks: [OTHER, JOHN],
};

export const OPEN: QueueSnapshot = {
  ...CLOSED,
  now: "2026-12-30T19:30:00.000Z",
  hours: { ...CLOSED.hours!, open: true, nextChange: "2026-12-30T22:00:00.000Z" },
  callbacks: [
    { ...JOHN, state: "dialing", tries: 1 },
    { ...OTHER, tries: 1 },
  ],
};
