import type { QueueHours } from "./types.js";

/** "09:00" as "9:00 AM", the way the browser writes times. */
export function formatTimeOfDay(hhmm: string): string {
  const [h, m] = hhmm.split(":").map(Number);
  return new Date(Date.UTC(2000, 0, 1, h, m)).toLocaleTimeString([], {
    hour: "numeric",
    minute: "2-digit",
    timeZone: "UTC",
  });
}

const day = (t: number, timeZone: string) => new Date(t).toLocaleDateString("en-CA", { timeZone });

/** "5:00 PM" later today, "Thu 9:00 AM" on another day, both on the queue's clock. */
export function formatChange(iso: string, now: string, timeZone: string): string {
  const t = Date.parse(iso);
  const clock = new Date(t).toLocaleTimeString([], {
    hour: "numeric",
    minute: "2-digit",
    timeZone,
  });
  if (day(t, timeZone) === day(Date.parse(now), timeZone)) return clock;
  return `${new Date(t).toLocaleDateString([], { weekday: "short", timeZone })} ${clock}`;
}

/** "9:00 AM to 5:00 PM", or "Closed today". */
export function formatToday(hours: QueueHours): string {
  if (hours.today.length === 0) return "Closed today";
  return hours.today
    .map((s) => `${formatTimeOfDay(s.opens)} to ${formatTimeOfDay(s.closes)}`)
    .join(", ");
}

/** The last three digits, all a busy screen needs: "…101". */
export function lastDigits(number: string): string {
  const digits = number.replace(/\D/g, "");
  return digits.length > 3 ? `…${digits.slice(-3)}` : number;
}
