/**
 * What Instantly's page reads and changes in ShipVoice Pro, through Pro's own
 * routes (useConsoleApi). Instantly sends; Pro keeps the connection, the
 * mailboxes' senders, the contacts, the templates and the prospect lists.
 * The functions keep the console's own names and arguments.
 */
import { useConsoleApi, type HostApi } from "@shipvoice/sdk-ui";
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
const project = (id: string) => `/projects/${enc(id)}`;
const instantly = (id: string) => `${project(id)}/instantly`;
const campaign = (id: string, c: string) =>
  `${instantly(id)}/campaigns/${enc(c)}`;

/** A read Pro answers with 404 when the feature is not set up yet. */
async function orNull<T>(read: Promise<T>): Promise<T | null> {
  try {
    return await read;
  } catch (e) {
    if ((e as { status?: number }).status === 404) return null;
    throw e;
  }
}

export function proOf(api: HostApi) {
  return {
    readInstantly: (p: string) => api.get<InstantlyState>(instantly(p)),
    setSendsAs: (p: string, mailboxId: string, personId: string | null) =>
      api.put<void>(`${instantly(p)}/mailboxes/${enc(mailboxId)}/sends-as`, {
        person_id: personId,
      }),
    listInstantlyCampaigns: (p: string) =>
      api.get<InstantlyCampaign[]>(`${instantly(p)}/campaigns`),
    createInstantlyCampaign: (p: string, c: InstantlyCampaignNew) =>
      api.post<InstantlyCampaign>(`${instantly(p)}/campaigns`, c),
    runInstantlyCampaign: (p: string, c: string, run: "pause" | "start") =>
      api.post<InstantlyCampaign>(`${campaign(p, c)}/${run}`),
    readInstantlyCampaign: (p: string, c: string) =>
      api.get<InstantlyCampaignDetail>(campaign(p, c)),
    saveInstantlySequence: (p: string, c: string, steps: InstantlyStep[]) =>
      api.put<InstantlyCampaignDetail>(`${campaign(p, c)}/sequence`, { steps }),
    addToInstantlyCampaign: (
      p: string,
      c: string,
      contactIds: string[],
      options: {
        variables?: Record<string, Record<string, string>>;
        check?: boolean;
      } = {},
    ) =>
      api.post<InstantlyAdded>(`${campaign(p, c)}/leads`, {
        contact_ids: contactIds,
        variables: options.variables ?? {},
        check: options.check ?? false,
      }),
    setInstantlyLinks: (p: string, links: InstantlyLinks | null) =>
      api.put<InstantlyState>(`${instantly(p)}/links`, links),
    setInstantlyCampaignMailboxes: (p: string, c: string, emails: string[]) =>
      api.put<InstantlyCampaignDetail>(`${campaign(p, c)}/mailboxes`, {
        emails,
      }),
    listEmailTemplates: (p: string) =>
      api.get<EmailTemplate[]>(`${project(p)}/email-templates`),
    saveEmailTemplate: (p: string, t: EmailTemplateNew) =>
      api.post<EmailTemplate>(`${project(p)}/email-templates`, t),
    listContacts: (q: {
      limit: number;
      offset: number;
      q?: string;
      everyone?: boolean;
    }) => {
      const params = new URLSearchParams({
        limit: String(q.limit),
        offset: String(q.offset),
      });
      if (q.q?.trim()) params.set("q", q.q.trim());
      if (q.everyone) params.set("everyone", "1");
      return api.get<{ contacts: InboxContact[]; count: number }>(
        `/inbox?${params}`,
      );
    },
    listSecrets: async (p: string) =>
      (await api.get<{ secrets: ProjectSecret[] }>(`${project(p)}/secrets`))
        .secrets,
    listProspectLists: (p: string) =>
      orNull(api.get<ProspectListsState>(`${project(p)}/prospect-lists`)),
    listProspects: (p: string, listId: string | null) =>
      orNull(
        api.get<{ prospects: ListedProspect[] }>(
          `${project(p)}/prospects/people${listId ? `?list=${enc(listId)}` : ""}`,
        ),
      ),
    sendToCampaign: (
      p: string,
      campaignId: string,
      pick: { list_id: string } | { prospect_ids: string[] },
    ) =>
      api.post<SentToCampaign>(`${project(p)}/prospect-lists/to-campaign`, {
        campaign_id: campaignId,
        ...pick,
      }),
  };
}

export type Pro = ReturnType<typeof proOf>;

/** Pro's routes this page uses, for the signed-in person. */
export function usePro(): Pro {
  const api = useConsoleApi();
  return useMemo(() => proOf(api), [api]);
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
