import { defineIntegrationUI } from "@shipvoice/sdk-ui";
import { Inbox } from "lucide-react";
import { MailboxesPanel } from "./mailboxes.js";
import { Gmail } from "./page.js";

export default defineIntegrationUI({
  id: "gmail",
  Page: Gmail,
  tabs: [
    { id: "mailboxes", label: "Mailboxes", icon: Inbox, Panel: MailboxesPanel },
  ],
});
export { Gmail, MailboxesPanel };
export type { Mailbox } from "./mailboxes.js";
