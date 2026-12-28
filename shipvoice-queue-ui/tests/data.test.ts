import { afterEach, beforeEach, expect, it, vi } from "vitest";

import { chartPoints, pollingSource } from "../src/index.js";
import { formatWait } from "../src/time.js";
import { BUSY } from "./snapshot.js";

beforeEach(() => void vi.useFakeTimers());
afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

it("polls with its headers, says what went wrong, and goes on", async () => {
  const fetch = vi
    .fn()
    .mockResolvedValueOnce(new Response(JSON.stringify(BUSY)))
    .mockResolvedValueOnce(new Response("", { status: 502 }))
    .mockResolvedValue(new Response(JSON.stringify(BUSY)));
  vi.stubGlobal("fetch", fetch);
  const onData = vi.fn();
  const onError = vi.fn();
  const headers = { Authorization: "Bearer t" };
  const stop = pollingSource("/queue", { init: { headers } }).subscribe(onData, onError);
  await vi.advanceTimersByTimeAsync(0);
  expect(fetch).toHaveBeenCalledWith("/queue", expect.objectContaining({ headers }));
  expect(onData).toHaveBeenCalledTimes(1);
  await vi.advanceTimersByTimeAsync(2000);
  expect(onError.mock.calls[0]![0].message).toBe("The queue answered 502.");
  await vi.advanceTimersByTimeAsync(2000);
  expect(onData).toHaveBeenCalledTimes(2);
  stop();
  await vi.advanceTimersByTimeAsync(10_000);
  expect(fetch).toHaveBeenCalledTimes(3);
});

it("says nothing about the request it cut off itself", async () => {
  vi.stubGlobal(
    "fetch",
    (_: string, { signal }: RequestInit) =>
      new Promise((_, reject) => signal!.addEventListener("abort", () => reject(signal!.reason))),
  );
  const onError = vi.fn();
  pollingSource("/queue").subscribe(vi.fn(), onError)();
  await vi.advanceTimersByTimeAsync(0);
  expect(onError).not.toHaveBeenCalled();
});

it("draws minutes for a short history and averages a long one", () => {
  const start = Date.parse("2026-12-28T10:00:00Z");
  const every = (minutes: number, n: number) =>
    Array.from({ length: n }, (_, i) => ({
      at: new Date(start + i * minutes * 60_000).toISOString(),
      waiting: i % 2,
      inUse: 4,
    }));
  expect(chartPoints(every(1, 3), 0)).toHaveLength(3);
  const day = chartPoints(every(10, 144), 0);
  expect(day).toHaveLength(48);
  expect(day[0]).toMatchObject({ inUse: 4, waiting: 0.3 });
  expect(chartPoints(every(1, 3), start + 60_000)).toHaveLength(2);
  expect(chartPoints([], 0)).toEqual([]);
});

it("writes waits as a clock", () => {
  expect([0, 65, 3725, -3].map(formatWait)).toEqual(["0:00", "1:05", "1:02:05", "0:00"]);
});
