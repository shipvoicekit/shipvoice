import { createRoot } from "react-dom/client";

import { QueuePage, QueueProvider, staticSource, type QueueSnapshot } from "../src/index.js";
import "./demo.css";

// The blocks with made-up data and no server: sample.html?closed for after hours.
const closed = new URLSearchParams(location.search).has("closed");
const NOW = closed ? "2026-12-31T00:10:00.000Z" : "2026-12-30T19:30:00.000Z";
const ago = (s: number) => new Date(Date.parse(NOW) - s * 1000).toISOString();

const open: QueueSnapshot = {
  queue: { id: "front-desk", name: "front-desk" },
  now: NOW,
  seats: { inUse: 2, max: 2 },
  hours: {
    open: true,
    timeZone: "America/Toronto",
    today: [{ opens: "09:00", closes: "17:00" }],
    nextChange: "2026-12-30T22:00:00.000Z",
  },
  callers: [
    {
      id: "w1",
      name: "John Doe",
      number: "+14165550101",
      stage: "ai",
      waitingSince: ago(200),
      position: 1,
    },
    { id: "w2", number: "+14165550102", stage: "ai", waitingSince: ago(35), position: 2 },
  ],
  callbacks: [
    {
      id: "7",
      callId: "c7",
      name: "Kai",
      number: "+14165550107",
      state: "dialing",
      waitingSince: ago(420),
      tries: 1,
    },
    {
      id: "8",
      callId: "c8",
      number: "+14165550108",
      state: "pending",
      waitingSince: ago(90),
      tries: 0,
    },
  ],
  active: [
    { id: "a1", number: "+14165550104", with: "ai", since: ago(60) },
    { id: "a2", number: "+14165550105", with: "ai", since: ago(30) },
  ],
  people: [],
  history: [],
  settings: {
    maxWaiting: 10,
    maxWaitSeconds: 600,
    callbackAfterSeconds: 180,
    webhookHost: "example.com",
    secretSet: true,
    livekitReady: true,
  },
};

const afterHours: QueueSnapshot = {
  ...open,
  seats: { inUse: 0, max: 2 },
  hours: { ...open.hours!, open: false, nextChange: "2026-12-31T14:00:00.000Z" },
  callers: [],
  active: [],
  callbacks: [
    {
      id: "9",
      callId: "c9",
      name: "John Doe",
      number: "+14165550101",
      state: "pending",
      waitingSince: ago(1500),
      tries: 0,
    },
    {
      id: "10",
      callId: "c10",
      number: "+14165550109",
      state: "pending",
      waitingSince: ago(300),
      tries: 0,
    },
  ],
};

createRoot(document.getElementById("root")!).render(
  <QueueProvider source={staticSource(closed ? afterHours : open)}>
    <QueuePage serverUrl="https://example.com/queue-api/" />
  </QueueProvider>,
);
