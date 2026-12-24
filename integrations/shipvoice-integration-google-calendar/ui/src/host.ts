/**
 * What this page asks its host for: the client's team, whose calendar is
 * connected, and the Google app they sign in through.
 */
declare module "@shipvoice/sdk-ui" {
  interface HostActions {
    /** The calendars of the people on the project's team. */
    teamCalendars?: TeamCalendarActions;
  }
}

/** Someone on the team, and the calendar they connected. */
export interface CalendarPerson {
  id: string;
  name: string;
  /** Their colour on the host's calendar, a CSS colour. */
  color: string;
  /** The account they signed in as; null until they connect a calendar. */
  connection: { account: string } | null;
}

export interface TeamCalendars {
  /** Where the project keeps its team's calendars; null until one is picked. */
  provider: string | null;
  people: CalendarPerson[];
}

export interface TeamCalendarActions {
  /** Null when no client is open. */
  read: () => Promise<TeamCalendars | null>;
  /** Whether the Google app is set up; rejects for someone who may not know. */
  appReady: () => Promise<boolean>;
  /** Makes Google Calendar the project's calendar. */
  useGoogle: () => Promise<void>;
  /** Starts a person's sign-in: Google's page to open, or the person once connected. */
  connect: (
    id: string,
  ) => Promise<{ url: string | null; person: CalendarPerson | null }>;
  /** A link the person opens to connect their own calendar. */
  signInLink: (id: string) => Promise<string>;
  /** Opens the host's team, to add people to it. */
  addPeople: () => void;
}
