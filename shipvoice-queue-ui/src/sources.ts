import type { QueueSnapshot } from "./types.js";

/** Where snapshots come from. Write your own for a WebSocket or a store. */
export interface QueueSource {
  /** Returns what stops it. */
  subscribe(onData: (s: QueueSnapshot) => void, onError: (e: Error) => void): () => void;
}

export interface PollingOptions {
  /** Default 2000. */
  intervalMs?: number;
  /** Passed to fetch: headers, credentials. */
  init?: RequestInit;
  /** Turns your own JSON into a QueueSnapshot. */
  map?: (json: unknown) => QueueSnapshot;
}

/** Reads `url` again and again, one request at a time. */
export function pollingSource(url: string, options: PollingOptions = {}): QueueSource {
  const { intervalMs = 2000, init, map = (json) => json as QueueSnapshot } = options;
  return {
    subscribe(onData, onError) {
      const stop = new AbortController();
      let timer: ReturnType<typeof setTimeout>;
      const run = async () => {
        try {
          const answer = await fetch(url, { ...init, signal: stop.signal });
          if (!answer.ok) throw new Error(`The queue answered ${answer.status}.`);
          const snapshot = map(await answer.json());
          if (!stop.signal.aborted) onData(snapshot);
        } catch (error) {
          if (!stop.signal.aborted)
            onError(error instanceof Error ? error : new Error(String(error)));
        }
        if (!stop.signal.aborted) timer = setTimeout(run, intervalMs);
      };
      void run();
      return () => {
        stop.abort();
        clearTimeout(timer);
      };
    },
  };
}

/** One snapshot that never changes, for tests, docs and screenshots. */
export function staticSource(snapshot: QueueSnapshot): QueueSource {
  return {
    subscribe(onData) {
      onData(snapshot);
      return () => {};
    },
  };
}
