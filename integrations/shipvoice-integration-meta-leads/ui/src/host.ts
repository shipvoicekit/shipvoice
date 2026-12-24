/**
 * What this page asks its host for: the leads the host reads from Meta's
 * forms and keeps, and the tags they carry.
 */
declare module "@shipvoice/sdk-ui" {
  interface HostActions {
    /** Leads the host reads from Meta's forms and keeps. */
    leadForms?: LeadFormsActions;
  }
}

/** A form that takes leads, as the host last read it. */
export interface LeadForm {
  id: string;
  name: string;
  page: string;
  /** Whether it asks for each; null when the service does not say. */
  asks_phone: boolean | null;
  asks_email: boolean | null;
  /** Leads read from this form since it was connected. */
  leads: number;
  last_lead_at: string | null;
}

export interface LeadFormsSettings {
  /** Tags every lead's contact gets. */
  tags: string[];
  /** Also tag the contact with the form's name. */
  tag_form: boolean;
}

export interface LeadFormsState {
  pages: { id: string; name: string }[];
  forms: LeadForm[];
  settings: LeadFormsSettings;
  last_read_at: string | null;
  next_read_at: string | null;
  /** What the service last refused, in its words; null when reading works. */
  problem: string | null;
}

/** Someone who filled in a form, and what they became. */
export interface FormLead {
  id: string;
  at: string;
  name: string;
  phone: string | null;
  email: string | null;
  form: string;
  /** What they said besides name, phone and email, in the form's words. */
  answers: { question: string; answers: string[] }[];
  /** The contact they became, or were matched to. */
  contact: { id: string; name: string } | null;
  /** The prospect a new lead waits as. Neither when the form took no phone number or email. */
  prospect: { id: string; name: string } | null;
}

/** The leads of one period. Days are the reader's, oldest first, ending today. */
export interface LeadCounts {
  leads: number;
  days: { day: string; leads: number }[];
}

export type FormLeadSort = "at" | "name" | "form";

export interface FormLeadQuery {
  q: string;
  sort: FormLeadSort;
  down: boolean;
  offset: number;
  limit: number;
}

/** One page, and how many match in all. */
export interface FormLeadPage {
  leads: FormLead[];
  total: number;
}

export interface LeadFormsActions {
  read: () => Promise<LeadFormsState>;
  /** Ask Meta now, instead of at the next minute. */
  readNow: () => Promise<LeadFormsState>;
  change: (settings: Partial<LeadFormsSettings>) => Promise<LeadFormsState>;
  /** The last days, today included; every lead when null. */
  counts: (days: number | null) => Promise<LeadCounts>;
  leads: (query: FormLeadQuery) => Promise<FormLeadPage>;
}
