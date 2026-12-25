/**
 * What this page asks its host for: the reminders that go out before an
 * appointment, and the appointments coming up.
 */
declare module "@shipvoice/sdk-ui" {
  interface HostActions {
    /** Reminders the host sends before the appointments it reads. */
    reminders?: RemindersActions;
  }
}

export type ReminderChannel = "call" | "text" | "email";

export interface Reminder {
  id: string;
  channel: ReminderChannel;
  /** Minutes before the appointment. */
  before: number;
  /** An email's subject. */
  subject: string;
  /** What a text or an email says, or a call leaves on a voicemail; empty leaves none. */
  body: string;
}

export interface RemindersSettings {
  on: boolean;
  /** Who calls and texts. */
  agent_id: string | null;
  /** Which mailbox the emails go out from. */
  mailbox_id: string | null;
  reminders: Reminder[];
}

export interface RemindersState extends RemindersSettings {
  /** The agents that can call, with the number each calls from. */
  agents: { id: string; name: string; number: string | null }[];
  mailboxes: { id: string; address: string }[];
}

/**
 * Where one appointment's reminders stand. 'waiting' has one still to come,
 * 'answered' picked up or wrote back, 'done' had them all, 'opted_out' asked
 * not to be contacted, and 'none' gets none.
 */
export type ReminderStanding =
  | "waiting"
  | "answered"
  | "done"
  | "opted_out"
  | "none";

export interface UpcomingAppointment {
  id: string;
  name: string;
  title: string;
  /** Whose appointment it is on the team; null when the calendar does not say. */
  with: string | null;
  starts_at: string;
  contact_id: string | null;
  standing: ReminderStanding;
  /** The next reminder, while one is still to come. */
  next: { channel: ReminderChannel; at: string } | null;
}

/** The appointments booked over the last days, by who booked them. */
export interface Bookings {
  /** One row a day, oldest first, in the project's time zone. */
  days: { day: string; agents: number; others: number }[];
  agents: number;
  others: number;
  /** When the calendar was last read. */
  read_at: string | null;
}

export interface RemindersActions {
  read: () => Promise<RemindersState>;
  save: (change: Partial<RemindersSettings>) => Promise<RemindersState>;
  /** The appointments coming up, soonest first. */
  upcoming: () => Promise<UpcomingAppointment[]>;
  bookings: (days: number) => Promise<Bookings>;
  /** Read the calendar again without waiting for the next round. */
  readNow: () => Promise<void>;
}
