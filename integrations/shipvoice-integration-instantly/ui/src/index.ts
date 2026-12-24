import { defineIntegrationUI } from "@shipvoice/sdk-ui";
import { Inbox, Megaphone } from "lucide-react";
import { Instantly } from "./page.js";
import { CampaignsPanel, MailboxesPanel } from "./panels.js";

export default defineIntegrationUI({
  id: "instantly",
  Page: Instantly,
  tabs: [
    { id: "mailboxes", label: "Mailboxes", icon: Inbox, Panel: MailboxesPanel },
    {
      id: "campaigns",
      label: "Campaigns",
      icon: Megaphone,
      Panel: CampaignsPanel,
    },
  ],
});
export { CampaignsPanel, Instantly, MailboxesPanel };
export type * from "./host.js";
export type {
  InstantlyCampaign,
  InstantlyMailbox,
  InstantlyState,
} from "./pro.js";
