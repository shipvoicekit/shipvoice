import type { ComponentType } from "react";

import type { ProvidedTool } from "./host.js";

/**
 * What a page may ask its host for beyond the integration's own routes: the
 * host's own records, such as its team, contacts and email templates. Every
 * action is optional. ShipVoice Pro offers them; a page run without Pro
 * (standaloneHost) has none, so a page checks for an action and leaves out
 * the part that needs it. A page never calls the host's routes itself.
 *
 * New actions are added one at a time, as a page needs them.
 */

/** Someone on the team. */
export interface Person {
  id: string;
  name: string;
}

/** A contact the host keeps, as a picker shows it. */
export interface ContactRef {
  id: string;
  name: string | null;
  email: string | null;
  company?: string | null;
}

/** One version of a step's email; two or more make an A/B test. */
export interface EmailVariant {
  subject: string;
  body: string;
}

/** One email in a sequence, sent a number of days after the one before. */
export interface EmailStep {
  wait_days: number;
  variants: EmailVariant[];
}

/** A whole sequence kept to start a campaign from. */
export interface EmailTemplate {
  id: string;
  name: string;
  /** Shown on every client of the agency. */
  agency: boolean;
  steps: EmailStep[];
  /** Monday 0 to Sunday 6; null keeps the campaign's own window. */
  days: number[] | null;
  from: string | null;
  to: string | null;
  editable: boolean;
  updated_at: string | null;
  last_used_at: string | null;
}

export interface EmailTemplateNew {
  name: string;
  steps: EmailStep[];
  agency?: boolean;
  days?: number[] | null;
  from?: string | null;
  to?: string | null;
}

/** Why a contact was left out, one line each. */
export interface LeftOut {
  contact_id: string;
  name: string;
  reason: string;
}

/** What adding contacts to an outreach campaign did, or would do on a check. */
export interface ContactsAdded {
  added: number;
  skipped: LeftOut[];
  /** Variables the sequence names that each person needs a value for. */
  variables?: string[];
  /** On a check: what each person would get. */
  people?: { contact_id: string; name: string; values: Record<string, string> }[];
}

/** A list of prospects the host keeps, and how many are on it. */
export interface ProspectList {
  id: string;
  name: string;
  count: number;
}

export interface ListedProspect {
  id: string;
  name: string;
  title: string;
  company: string;
  email: string | null;
  email_status: "verified" | "guessed" | "none";
  status: "new" | "in_campaign" | "skipped" | "moved";
  campaign: { id: string; name: string } | null;
}

export interface ProspectsSent {
  added: number;
  already_in_campaign: number;
  instantly_skipped: number;
  moved: number;
  no_email: number;
  skipped: number;
}

/** Where each person's own link is made, such as report_link, when they join a campaign. */
export interface PersonLinks {
  variable: string;
  url: string;
  /** The name of the host's secret sent with the request. */
  secret: string;
  by: string;
}

/** A mailbox someone on the team signed in, as the host keeps it. */
export interface TeamMailbox {
  id: string;
  address: string;
  owner_id: string | null;
  /** True when it is the signed-in person's own. */
  mine: boolean;
  owner_name?: string | null;
  /** The signed-in person may disconnect it: its owner, or an agency owner. */
  can_remove?: boolean;
  status: string;
  problem: string | null;
  last_read_at: string | null;
  /** The sign-in lets it send; a read-only one signs in again to send. */
  can_send?: boolean;
  /** Its owner lets agents use it on calls. */
  agents?: boolean;
  /** Its owner keeps its mail to themselves; the team does not see it. */
  private?: boolean;
}

/** The mail of a period with this client's contacts, on every mailbox. */
export interface MailOverview {
  /** When a mailbox was last read; null when none was. */
  read_at: string | null;
  received: number;
  sent: number;
  days: { day: string; received: number; sent: number }[];
  /** Each mailbox's part; null counts are a teammate's private mail. */
  mailboxes: (TeamMailbox & { received: number | null; sent: number | null })[];
}

/** One of the host's alerts that posts to a channel. */
export interface PostingAlert {
  id: string;
  name: string;
  /** What sets it off, in the host's words: "Above 5 calls in an hour, every agent". */
  when: string;
  last_fired_at: string | null;
  on: boolean;
}

/** One message an alert posted to a channel, and whether it arrived. */
export interface AlertDelivery {
  at: string;
  alert: string;
  kind: "fired" | "repeat" | "resolved";
  delivered: boolean;
  /** Why it did not arrive, in the vendor's words. */
  error: string | null;
}

/** A place the host's alerts post to, once connected. */
export interface AlertChannel {
  /** Where they post: the channel, or the workspace it belongs to. */
  name: string;
}

/** An image or GIF from the host's library. */
export interface Media {
  id: string;
  name: string;
  kind: "image" | "gif";
  url: string;
}

/** The host's library of images. */
export interface MediaActions {
  /** A hook: an address an img tag can load for a media url, or null until there is one. */
  useSrc: (url: string | null | undefined) => string | null;
  /** The host's dialog to pick one, upload one, or take the current one off. */
  Picker: ComponentType<{
    open: boolean;
    onOpenChange: (open: boolean) => void;
    /** The id of the one picked now. */
    current: string | null;
    onPick: (id: string | null) => Promise<void>;
  }>;
}

/** A draft outreach campaign to make, with its whole sequence. */
export interface OutreachCampaignNew {
  name: string;
  /** The addresses it sends from. */
  mailbox_ids: string[];
  days: number[];
  from: string;
  to: string;
  steps?: EmailStep[];
  /** The host's template it started from, so the host can say when it was last used. */
  template_id?: string;
}

/** An outreach campaign as a list shows it. */
export interface OutreachCampaign {
  id: string;
  name: string;
  status: "active" | "paused" | "draft" | "completed";
  leads: number;
  sent: number;
  replies: number;
}

export interface HostActions {
  /** Images a page may attach to what it sends. */
  media?: MediaActions;
  /**
   * The host's alerts, for an integration they post to. 'channel' is the
   * integration's id. The host keeps what connect is given sealed, after the
   * vendor answers for it.
   */
  alerts?: {
    /** The project's alerts that post there, and every message they sent, newest first. */
    posting: (channel: string) => Promise<{ alerts: PostingAlert[]; deliveries: AlertDelivery[] }>;
    turn: (alertId: string, on: boolean) => Promise<void>;
    connect: (channel: string, values: Record<string, string>) => Promise<AlertChannel>;
  };
  /** The team, for picking who something belongs to. */
  people?: () => Promise<Person[]>;
  /** Contacts that match the words, with an email when the host has one. */
  searchContacts?: (words: string) => Promise<ContactRef[]>;
  /** The host's email sequence templates. */
  emailTemplates?: {
    list: () => Promise<EmailTemplate[]>;
    save: (template: EmailTemplateNew) => Promise<EmailTemplate>;
  };
  /**
   * Outreach the host joins to its contacts: who each sending mailbox sends as,
   * contacts added to a campaign (the host keeps their values, and leaves out
   * anyone it should), and each person's own link.
   */
  outreach?: {
    senders: () => Promise<Record<string, string | null>>;
    setSender: (mailbox: string, personId: string | null) => Promise<void>;
    addContacts: (
      campaignId: string,
      contactIds: string[],
      options?: { variables?: Record<string, Record<string, string>>; check?: boolean },
    ) => Promise<ContactsAdded>;
    /** Makes a draft campaign through the host, which keeps the template it came from. */
    createCampaign?: (campaign: OutreachCampaignNew) => Promise<OutreachCampaign>;
    links?: {
      read: () => Promise<PersonLinks | null>;
      save: (links: PersonLinks | null) => Promise<void>;
      secrets: () => Promise<string[]>;
    };
  };
  /** The host's prospect lists, and sending them to an outreach campaign. */
  prospects?: {
    lists: () => Promise<ProspectList[] | null>;
    people: (listId: string | null) => Promise<ListedProspect[]>;
    send: (
      campaignId: string,
      pick: { list_id: string } | { prospect_ids: string[] },
    ) => Promise<ProspectsSent>;
  };
  /** Mailboxes each person signed in to the host themselves (Gmail). */
  teamMailboxes?: {
    list: () => Promise<TeamMailbox[]>;
    /** The mail of the last 'days' days, today with them. */
    overview: (days: number) => Promise<MailOverview>;
    /** Reads every mailbox now instead of at the next round. */
    readNow: () => Promise<void>;
    remove: (id: string) => Promise<void>;
    setPrivate: (id: string, on: boolean) => Promise<void>;
    setAgentUse: (id: string, on: boolean) => Promise<void>;
    /** Starts a sign-in to one more mailbox; answers the page to open. */
    connect?: () => Promise<string>;
    /** What an agent can do through a mailbox its owner lets agents use. */
    tools?: () => Promise<ProvidedTool[]>;
    /** How a sign-in that just came back went; null when none did. */
    returned?: { result: string; why?: string } | null;
  };
}
