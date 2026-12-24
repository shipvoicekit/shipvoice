import { defineIntegrationUI } from "@shipvoice/sdk-ui";
import { Inbox } from "lucide-react";
import { Instantly } from "./page.js";
import { MailboxesPanel } from "./panels.js";

export default defineIntegrationUI({
  id: "instantly",
  Page: Instantly,
  tabs: [
    { id: "mailboxes", label: "Mailboxes", icon: Inbox, Panel: MailboxesPanel },
  ],
});
export { Instantly, MailboxesPanel };
export type * from "./host.js";
export type { InstantlyMailbox, InstantlyState } from "./pro.js";
