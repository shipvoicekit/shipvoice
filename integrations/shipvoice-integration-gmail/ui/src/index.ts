import { defineIntegrationUI } from "@shipvoice/sdk-ui";
import { Inbox } from "lucide-react";
import { MailboxesPanel } from "./mailboxes.js";

export default defineIntegrationUI({
  id: "gmail",
  tabs: [
    { id: "mailboxes", label: "Mailboxes", icon: Inbox, Panel: MailboxesPanel },
  ],
});
export { MailboxesPanel };
export type { Mailbox } from "./mailboxes.js";
