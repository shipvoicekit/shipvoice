/**
 * What this page asks its host for: the client's Setmore appointments, as the
 * host reads them.
 */
declare module "@shipvoice/sdk-ui" {
  interface HostActions {
    /** The Setmore appointments the host reads for the client. */
    setmore?: SetmoreActions;
  }
}

export interface UpcomingAppointment {
  id: string;
  /** Null when Setmore has no phone or email for them. */
  name: string | null;
  title: string;
  /** Whose appointment it is, as Setmore names them. */
  with: string | null;
  starts_at: string;
  contact_id: string | null;
}

/** The appointments booked over the last days, by who booked them. */
export interface Bookings {
  /** One row a day, oldest first, in the project's time zone. */
  days: { day: string; agents: number; others: number }[];
  agents: number;
  others: number;
  /** When Setmore was last read. */
  read_at: string | null;
}

export interface SetmoreActions {
  /** The appointments coming up, soonest first. */
  upcoming: () => Promise<UpcomingAppointment[]>;
  bookings: (days: number) => Promise<Bookings>;
  /** Read Setmore again without waiting for the next round. */
  readNow: () => Promise<void>;
}
