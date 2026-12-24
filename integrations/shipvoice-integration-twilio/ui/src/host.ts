/**
 * What these tabs ask their host for: the numbers of a saved Twilio account,
 * what Twilio has for sale, a purchase, and recording on the account's
 * trunks. A call that fails rejects with the words to show.
 */
declare module "@shipvoice/sdk-ui" {
  interface HostActions {
    /** The project's Twilio accounts, each named by its connection's id. */
    twilio?: TwilioActions;
  }
}

export type NumberType = "local" | "toll_free" | "mobile";

/** A number the account has. */
export type PhoneNumber = {
  /** In E.164, such as +14165550100. */
  number: string;
  label: string;
  country: string;
  type: string;
  voice: boolean;
  sms: boolean;
  mms: boolean;
  /** Where its calls go today: agent, sip, webhook or none. */
  points: string;
  answering: boolean;
  monthly_price?: string | null;
  currency?: string | null;
};

/** A number Twilio would sell, with today's monthly price. */
export type NumberOffer = {
  number: string;
  country: string;
  type: string;
  locality: string;
  voice: boolean;
  sms: boolean;
  mms: boolean;
  monthly_price?: string | null;
  currency?: string | null;
  /** What the country asks for before it is sold, in words. */
  requirement: string;
};

export type NumberSearch = {
  country: string;
  type: NumberType;
  area_code?: string;
  contains?: string;
  voice?: boolean;
  sms?: boolean;
};

export type TrunkMode =
  | "do-not-record"
  | "record-from-answer"
  | "dual-record-from-answer";

/** A SIP trunk of the account, with the numbers on it and the agent on each. */
export type Trunk = {
  sid: string;
  name: string;
  mode: string;
  numbers: {
    number: string;
    agent_name?: string | null;
    /** Whether that agent has Record calls on; null when there is no agent. */
    agent_records?: boolean | null;
  }[];
};

export interface TwilioActions {
  numbers: (account: string) => Promise<PhoneNumber[]>;
  /** Free: what is for sale. */
  search: (account: string, query: NumberSearch) => Promise<NumberOffer[]>;
  /** Charged to the account now. A repeat with the same key buys nothing more. */
  buy: (
    account: string,
    offer: NumberOffer,
    key: string,
  ) => Promise<{ number: string }>;
  trunks: (account: string) => Promise<Trunk[]>;
  setRecording: (
    account: string,
    trunk: string,
    mode: TrunkMode,
  ) => Promise<Trunk[]>;
}
