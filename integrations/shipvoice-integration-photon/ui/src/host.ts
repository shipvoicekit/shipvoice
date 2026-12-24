/** What this page asks its host for: who answers the client's Photon lines. */
declare module "@shipvoice/sdk-ui" {
  interface HostActions {
    /** The project's Photon lines. */
    photon?: PhotonActions;
  }
}

export type PhotonSettings = {
  /** Whether Photon posts messages to this host: refused when it cannot. */
  state: string;
  /** Why it was refused, in words. */
  problem?: string | null;
  /** The agent that answers; null when the team does. */
  agent_id?: string | null;
  /** The channels a message has come in on, such as imessage. */
  channels: string[];
};

export interface PhotonActions {
  /** Null when Photon is not connected. */
  read: () => Promise<PhotonSettings | null>;
  /** The client's agents, to pick from. */
  agents: () => Promise<{ id: string; name: string }[]>;
  /** Pick the agent that answers, or null for the team. */
  setAgent: (agentId: string | null) => Promise<PhotonSettings>;
}
