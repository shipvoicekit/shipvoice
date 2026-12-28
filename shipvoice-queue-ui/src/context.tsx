import { createContext, useContext, useEffect, useState, type ReactNode } from "react";

import type { QueueSource } from "./sources.js";
import type { QueueSnapshot } from "./types.js";

export interface QueueState {
  /** Null until the first answer. The last good one stays while there is an error. */
  snapshot: QueueSnapshot | null;
  error: Error | null;
  /** On the server's clock, and ticking every second. */
  secondsSince: (iso: string) => number;
}

const QueueContext = createContext<QueueState | null>(null);

export interface QueueProviderProps {
  /** Make it once, outside the component or in useMemo: a new source starts over. */
  source: QueueSource;
  children: ReactNode;
}

export function QueueProvider({ source, children }: QueueProviderProps) {
  const [data, setData] = useState<{ snapshot: QueueSnapshot; skew: number } | null>(null);
  const [error, setError] = useState<Error | null>(null);
  const [, tick] = useState(0);

  useEffect(
    () =>
      source.subscribe((snapshot) => {
        setData({ snapshot, skew: Date.parse(snapshot.now) - Date.now() });
        setError(null);
      }, setError),
    [source],
  );
  useEffect(() => {
    const timer = setInterval(() => tick((n) => n + 1), 1000);
    return () => clearInterval(timer);
  }, []);

  const secondsSince = (iso: string) =>
    Math.max(0, (Date.now() + (data?.skew ?? 0) - Date.parse(iso)) / 1000);
  return (
    <QueueContext.Provider value={{ snapshot: data?.snapshot ?? null, error, secondsSince }}>
      {children}
    </QueueContext.Provider>
  );
}

export function useQueue(): QueueState {
  const state = useContext(QueueContext);
  if (!state) throw new Error("useQueue needs a <QueueProvider> around it.");
  return state;
}
