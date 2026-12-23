/**
 * The posting brief, to and from the X account.
 *
 * The page holds a switch, the brief and the schedule; the account holds the
 * brief only while it is on and has words. These two pure functions are the
 * only place the two meet.
 */
import type { XMarketing } from "./host.js";

export type PostingSettings = {
  on: boolean;
  brief: string;
  /** 0 is Monday, as in the business hours. */
  days: number[];
  /** 'HH:MM' on the client's clock. */
  times: string[];
  maxPerDay: number;
  links: boolean;
};

export const MAX_TIMES = 6;
export const DEFAULT_POSTING: PostingSettings = {
  on: false,
  brief: "",
  days: [0, 1, 2, 3, 4],
  times: ["09:00", "15:00"],
  maxPerDay: 2,
  links: false,
};

const CLOCK = /^([01]\d|2[0-3]):[0-5]\d$/;

/** The page's settings as saved, or the defaults, switched off, with none. */
export function postingFrom(
  saved: XMarketing | null | undefined,
): PostingSettings {
  const p = saved;
  if (!p) return DEFAULT_POSTING;
  return {
    on: true,
    brief: p.brief,
    days: p.days ?? DEFAULT_POSTING.days,
    times: p.times ?? DEFAULT_POSTING.times,
    maxPerDay: p.max_per_day ?? DEFAULT_POSTING.maxPerDay,
    links: p.links ?? false,
  };
}

/**
 * The section to save, or null to leave it out (off, or no brief yet). Days
 * and times are sorted and each kept once; a time that is not a clock time is
 * dropped, and with none left the defaults are kept.
 */
export function postingTo(settings: PostingSettings): XMarketing | null {
  const brief = settings.brief.trim();
  if (!settings.on || !brief) return null;
  const days = [...new Set(settings.days)].sort((a, b) => a - b);
  const times = [
    ...new Set(settings.times.filter((t) => CLOCK.test(t))),
  ].sort();
  return {
    brief,
    days: days.length ? days : DEFAULT_POSTING.days,
    times: times.length ? times.slice(0, MAX_TIMES) : DEFAULT_POSTING.times,
    max_per_day: Math.min(Math.max(1, Math.round(settings.maxPerDay)), 10),
    links: settings.links,
  };
}
