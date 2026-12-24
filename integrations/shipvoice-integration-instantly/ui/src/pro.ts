/**
 * What Instantly's page reads and changes. Instantly's own records (mailboxes,
 * campaigns, steps, leads by email) come from this integration's routes, which
 * need only the API key. The host's records (its team, who each mailbox sends
 * as, contacts, templates, prospect lists, each person's link) come from host
 * actions, and only when the host offers them: ShipVoice Pro does, a page run
 * on its own does not. The functions keep the console's names and arguments.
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

/** Where the client makes a link of each person's own, such as report_link. */
export type InstantlyLinks = {
  variable: string;
  url: string;
  secret: string;
  by: string;
};

export type InstantlyState = {
  connected: boolean;
  links?: InstantlyLinks | null;
  problem: string | null;
  last_sync_at: string | null;
  key_last4: string | null;
  mailboxes: InstantlyMailbox[];
  people: InstantlyPerson[];
};

export type InstantlyCampaign = {
  id: string;
  name: string;
  status: "active" | "paused" | "draft" | "completed";
  leads: number;
  sent: number;
  replies: number;
};

export type InstantlySkip = {
  contact_id: string;
  name: string;
  reason: string;
};
export type InstantlyAdded = {
  added: number;
  skipped: InstantlySkip[];
  variables?: string[];
  people?: {
    contact_id: string;
    name: string;
    values: Record<string, string>;
  }[];
};

export type InstantlyCampaignNew = {
  name: string;
  mailbox_ids: string[];
  days: number[];
  from: string;
  to: string;
  subject?: string;
  body?: string;
  steps?: InstantlyStep[];
  template_id?: string;
};

export type InstantlyVariant = { subject: string; body: string };
export type InstantlyStep = { wait_days: number; variants: InstantlyVariant[] };

export type InstantlyCampaignDetail = InstantlyCampaign & {
  mailbox_ids: string[];
  days: number[];
  from: string;
  to: string;
  steps: InstantlyStep[];
};

export type EmailTemplate = {
  id: string;
  name: string;
  agency: boolean;
  steps: InstantlyStep[];
  days: number[] | null;
  from: string | null;
  to: string | null;
  editable: boolean;
  updated_at: string | null;
  last_used_at: string | null;
};

export type EmailTemplateNew = {
  name: string;
  steps: InstantlyStep[];
  agency?: boolean;
  days?: number[] | null;
  from?: string | null;
  to?: string | null;
};

/** A contact as the contacts list gives it; only what this page reads. */
export type InboxContact = {
  id: string;
  address: string;
  name: string | null;
  email?: string | null;
  company?: string | null;
};

export type ProjectSecret = { name: string; last4: string; created_at: string };

export type ProspectList = {
  id: string;
  name: string;
  count: number;
  created_at: string;
};
export type ListedProspect = {
  id: string;
  name: string;
  title: string;
  company: string;
  email: string | null;
  email_status: "verified" | "guessed" | "none";
  status: "new" | "in_campaign" | "skipped" | "moved";
  campaign: { id: string; name: string } | null;
};
export type ProspectListsState = { lists: ProspectList[]; total: number };
export type SentToCampaign = {
  added: number;
  already_in_campaign: number;
  instantly_skipped: number;
  moved: number;
  no_email: number;
  skipped: number;
};

const OWN = new Set([
  "firstname",
  "lastname",
  "companyname",
  "email",
  "phone",
  "website",
  "personalization",
]);

/** Variables a sequence names beyond Instantly's own and the sender's. */
export function extraVariables(steps: InstantlyStep[]): string[] {
  const found: string[] = [];
  for (const step of steps) {
    for (const v of step.variants) {
      for (const m of `${v.subject} ${v.body}`.matchAll(
        /\{\{\s*([A-Za-z_]\w*)\s*\}\}/g,
      )) {
        const name = m[1] ?? "";
        const low = name.toLowerCase();
        if (
          OWN.has(low) ||
          low.startsWith("sendingaccount") ||
          low.startsWith("account")
        )
          continue;
        if (!found.includes(name)) found.push(name);
      }
    }
  }
  return found;
}

const enc = encodeURIComponent;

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
    contacts: a.outreach !== undefined && a.searchContacts !== undefined,
    templates: a.emailTemplates !== undefined,
    prospects: a.prospects !== undefined && a.outreach !== undefined,
    links: a.outreach?.links !== undefined,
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
    const [people, senders, links] = await Promise.all([
      a.people ? a.people() : Promise.resolve([]),
      a.outreach
        ? a.outreach.senders()
        : Promise.resolve({} as Record<string, string | null>),
      a.outreach?.links ? a.outreach.links.read() : Promise.resolve(null),
    ]);
    return {
      connected: true,
      problem: null,
      last_sync_at: null,
      key_last4: null,
      links,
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
    listInstantlyCampaigns: (_p: string) =>
      api.get<InstantlyCampaign[]>("/campaigns"),
    createInstantlyCampaign: (_p: string, c: InstantlyCampaignNew) =>
      a.outreach?.createCampaign
        ? a.outreach.createCampaign(c)
        : api.post<InstantlyCampaign>("/campaigns", {
            name: c.name,
            mailboxes: c.mailbox_ids,
            days: c.days,
            from: c.from,
            to: c.to,
            steps: c.steps ?? [
              {
                wait_days: 0,
                variants: [{ subject: c.subject ?? "", body: c.body ?? "" }],
              },
            ],
          }),
    runInstantlyCampaign: (_p: string, id: string, run: "pause" | "start") =>
      api.post<InstantlyCampaign>(`/campaign/${run}`, { id }),
    readInstantlyCampaign: (_p: string, id: string) =>
      api.get<InstantlyCampaignDetail>(`/campaign?id=${enc(id)}`),
    saveInstantlySequence: (_p: string, id: string, steps: InstantlyStep[]) =>
      api.post<InstantlyCampaignDetail>("/campaign/steps", { id, steps }),
    setInstantlyCampaignMailboxes: (_p: string, id: string, emails: string[]) =>
      api.post<InstantlyCampaignDetail>("/campaign/mailboxes", {
        id,
        mailboxes: emails,
      }),
    addToInstantlyCampaign: (
      _p: string,
      c: string,
      contactIds: string[],
      options: {
        variables?: Record<string, Record<string, string>>;
        check?: boolean;
      } = {},
    ) =>
      need(a.outreach, "Adding contacts").addContacts(c, contactIds, options),
    addByEmail: (c: string, emails: string[]) =>
      api.post<InstantlyAdded>("/campaign/leads", {
        id: c,
        leads: emails.map((email) => ({ email })),
      }),
    setInstantlyLinks: async (p: string, links: InstantlyLinks | null) => {
      await need(a.outreach?.links, "Links per person").save(links);
      return readInstantly(p);
    },
    listSecrets: async (_p: string): Promise<ProjectSecret[]> =>
      (await need(a.outreach?.links, "Links per person").secrets()).map(
        (name) => ({
          name,
          last4: "",
          created_at: "",
        }),
      ),
    listEmailTemplates: (_p: string) =>
      need(a.emailTemplates, "Templates").list(),
    saveEmailTemplate: (_p: string, t: EmailTemplateNew) =>
      need(a.emailTemplates, "Templates").save(t),
    listContacts: async (q: {
      limit: number;
      offset: number;
      q?: string;
      everyone?: boolean;
    }) => {
      const contacts = await need(a.searchContacts, "Contacts")(q.q ?? "");
      return {
        contacts: contacts.map((c) => ({
          ...c,
          address: c.email ?? "",
        })) as InboxContact[],
        count: contacts.length,
      };
    },
    listProspectLists: async (
      _p: string,
    ): Promise<ProspectListsState | null> => {
      const lists = await need(a.prospects, "Prospect lists").lists();
      return lists
        ? {
            lists: lists.map((l) => ({ ...l, created_at: "" })),
            total: lists.reduce((n, l) => n + l.count, 0),
          }
        : null;
    },
    listProspects: async (_p: string, listId: string | null) => ({
      prospects: await need(a.prospects, "Prospect lists").people(listId),
    }),
    sendToCampaign: (
      _p: string,
      campaignId: string,
      pick: { list_id: string } | { prospect_ids: string[] },
    ) => need(a.prospects, "Prospect lists").send(campaignId, pick),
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

/** How long ago, in words: "3 minutes ago". */
export function ago(at: string, now = Date.now()): string {
  const seconds = Math.round((new Date(at).getTime() - now) / 1000);
  const fmt = new Intl.RelativeTimeFormat(undefined, { numeric: "auto" });
  const units: [Intl.RelativeTimeFormatUnit, number][] = [
    ["day", 86_400],
    ["hour", 3_600],
    ["minute", 60],
  ];
  for (const [unit, size] of units) {
    if (Math.abs(seconds) >= size)
      return fmt.format(Math.round(seconds / size), unit);
  }
  return fmt.format(0, "minute");
}
