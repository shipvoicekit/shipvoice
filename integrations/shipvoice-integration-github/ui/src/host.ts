/**
 * What this page asks its host for: a webhook of the host's own, added to a
 * repository by hand. The host makes its address and secret, checks each
 * delivery against them and adds a release's notes to Knowledge.
 */
declare module "@shipvoice/sdk-ui" {
  interface HostActions {
    /** The project's GitHub webhook. */
    github?: GithubActions;
  }
}

export type GithubDelivery = {
  id: string;
  event: string;
  repository: string | null;
  /** added, skipped or failed. */
  result: string;
  detail: string;
  knowledge_id: string | null;
  received_at: string;
};

/** A repository that has delivered to this address, and whether its releases are added. */
export type GithubRepository = {
  /** owner/name, as GitHub sends it. */
  name: string;
  /** False: its deliveries are recorded and its releases skipped. */
  on: boolean;
  last_delivery_at: string;
  /** Releases from it added to Knowledge. */
  added: number;
};

export type GithubConnection = {
  /** Paste as the webhook's Payload URL. */
  address: string;
  last4: string;
  repository: string | null;
  verified_at: string | null;
  releases_to_knowledge: boolean;
  connected_at: string;
  /** Every repository heard from, newest delivery first. */
  repositories: GithubRepository[];
  deliveries: GithubDelivery[];
};

/** Connect's answer: the secret, shown once. */
export type GithubConnected = GithubConnection & {
  secret: string;
  problem: string | null;
};

export interface GithubActions {
  read: () => Promise<GithubConnection | null>;
  /** Makes a new address and secret, in place of any there. */
  connect: () => Promise<GithubConnected>;
  switchReleases: (on: boolean) => Promise<GithubConnection | null>;
  switchRepository: (
    repository: string,
    on: boolean,
  ) => Promise<GithubConnection | null>;
  remove: () => Promise<void>;
}
