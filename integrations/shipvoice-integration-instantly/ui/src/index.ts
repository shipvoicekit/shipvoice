import { defineIntegrationUI } from "@shipvoice/sdk-ui";
import { Inbox, Megaphone } from "lucide-react";
import { CampaignsPanel, MailboxesPanel } from "./panels.js";

export default defineIntegrationUI({
  id: "instantly",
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
export { CampaignsPanel, MailboxesPanel };
export type {
  InstantlyCampaign,
  InstantlyMailbox,
  InstantlyState,
} from "./pro.js";
