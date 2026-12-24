/**
 * What Instantly's page reads and changes. Its mailboxes come from this
 * integration's routes, which need only the API key. The host's records (its
 * team, and who each mailbox sends as) come from host actions, and only when
 * the host offers them: ShipVoice Pro does, a page run on its own does not.
 */
import {
  useHostActions,
  useHostApi,
  type HostActions,
  type HostApi,
} from "@shipvoice/sdk-ui";
import { useMemo } from "react";

/** One sending mailbox in the Instantly workspace. */
export type InstantlyMailbox = {
  id: string;
  address: string;
  /** The person on the team it sends as; null until someone picks one. */
  sends_as_id: string | null;
  sends_as_name: string | null;
  /** Instantly's warm-up state, in its own words where it has them. */
  warmup: "healthy" | "warming" | "paused" | "problem";
  warmup_score: number | null;
  daily_limit: number | null;
  /** Campaign emails sent from it today, in the workspace's time zone. */
  sent_today: number;
  /** Replies to it in the last 7 days, auto-replies left out. */
  replies_7d: number;
  /** Active campaigns that send from it. */
  campaigns: number;
  problem: string | null;
  mine?: boolean;
};

export type InstantlyPerson = { id: string; name: string };

export type InstantlyState = {
  connected: boolean;
  problem: string | null;
  last_sync_at: string | null;
  key_last4: string | null;
  mailboxes: InstantlyMailbox[];
  people: InstantlyPerson[];
};

/** The empty workspace a page shows before Instantly is connected. */
const NOT_CONNECTED: InstantlyState = {
  connected: false,
  problem: null,
  last_sync_at: null,
  key_last4: null,
  mailboxes: [],
  people: [],
};

type RawMailbox = Omit<InstantlyMailbox, "sends_as_id" | "sends_as_name">;

function need<T>(action: T | undefined, what: string): T {
  if (action === undefined) throw new Error(`${what} needs ShipVoice.`);
  return action;
}

/** What this host lets the page do beyond Instantly itself. */
export function offersOf(a: HostActions) {
  return {
    senders: a.outreach !== undefined && a.people !== undefined,
  };
}

export function proOf(api: HostApi, a: HostActions) {
  async function readInstantly(_project: string): Promise<InstantlyState> {
    let boxes: RawMailbox[];
    try {
      boxes = await api.get<RawMailbox[]>("/mailboxes");
    } catch (e) {
      if ((e as { status?: number }).status === 404) return NOT_CONNECTED;
      throw e;
    }
    const [people, senders] = await Promise.all([
      a.people ? a.people() : Promise.resolve([]),
      a.outreach
        ? a.outreach.senders()
        : Promise.resolve({} as Record<string, string | null>),
    ]);
    return {
      connected: true,
      problem: null,
      last_sync_at: null,
      key_last4: null,
      people,
      mailboxes: boxes.map((b) => {
        const id = senders[b.address] ?? null;
        return {
          ...b,
          sends_as_id: id,
          sends_as_name: people.find((p) => p.id === id)?.name ?? null,
        };
      }),
    };
  }

  return {
    readInstantly,
    setSendsAs: (_p: string, mailbox: string, personId: string | null) =>
      need(a.outreach, "Picking who a mailbox sends as").setSender(
        mailbox,
        personId,
      ),
  };
}

export type Pro = ReturnType<typeof proOf>;

/** Instantly's own routes and the host's actions, for this page. */
export function usePro(): Pro {
  const api = useHostApi();
  const actions = useHostActions();
  return useMemo(() => proOf(api, actions), [api, actions]);
}

/** What the host offers beyond Instantly; a part that needs one is left out without it. */
export function useOffers() {
  const actions = useHostActions();
  return useMemo(() => offersOf(actions), [actions]);
}
