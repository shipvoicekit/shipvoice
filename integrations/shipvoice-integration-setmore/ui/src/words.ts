import type { Reminder, ReminderChannel, RemindersState } from "./host.js";

export const CHANNELS: Record<ReminderChannel, string> = {
  call: "Call",
  text: "Text",
  email: "Email",
};

export const BEFORE = [
  { minutes: 2880, label: "2 days before" },
  { minutes: 1440, label: "1 day before" },
  { minutes: 120, label: "2 hours before" },
];

export function beforeName(minutes: number): string {
  return (
    BEFORE.find((b) => b.minutes === minutes)?.label ??
    `${minutes} minutes before`
  );
}

const TEXT =
  "Hi {first_name}, a reminder of your appointment with {business_name} on {appointment_date} at {appointment_time}.";

/** What each channel starts with. A call says it itself and leaves no voicemail. */
export function wordsFor(channel: ReminderChannel): {
  subject: string;
  body: string;
} {
  if (channel === "call") return { subject: "", body: "" };
  if (channel === "text") return { subject: "", body: TEXT };
  return { subject: "Your appointment on {appointment_date}", body: TEXT };
}

/** The next reminder to add: the first time nothing goes out at. */
export function newReminder(had: readonly Reminder[]): Reminder {
  const free = BEFORE.find((b) => !had.some((r) => r.before === b.minutes));
  const channel: ReminderChannel = had.length === 0 ? "call" : "text";
  return {
    id: crypto.randomUUID(),
    channel,
    before: (free ?? BEFORE[0]!).minutes,
    ...wordsFor(channel),
  };
}

/** What stands in the way of turning reminders on, or null. */
export function missing(state: RemindersState): string | null {
  if (state.reminders.length === 0) return "Add a reminder first.";
  const by = (c: ReminderChannel) =>
    state.reminders.some((r) => r.channel === c);
  if (by("call") || by("text")) {
    const agent = state.agents.find((a) => a.id === state.agent_id);
    if (!agent) return "Choose which agent calls and texts.";
    if (!agent.number) return `${agent.name} needs a phone number first.`;
  }
  if (by("email") && !state.mailboxes.some((m) => m.id === state.mailbox_id)) {
    return "Choose which mailbox the emails go out from.";
  }
  return null;
}
