/**
 * A mailbox that is only read: nobody, no agent and no campaign sends from it.
 * Its owner switches it, or an agency owner. A host that cannot do it leaves
 * the action out, and the page shows no switch.
 */
import type { HostActions, TeamMailbox } from "@shipvoice/sdk-ui";

export type Mailbox = TeamMailbox & {
  /** It is read, and nothing sends from it. */
  read_only?: boolean;
};

export type Mailboxes = NonNullable<HostActions["teamMailboxes"]> & {
  setReadOnly?: (id: string, on: boolean) => Promise<void>;
};
