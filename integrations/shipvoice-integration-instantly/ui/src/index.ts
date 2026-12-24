import { defineIntegrationUI } from "@shipvoice/sdk-ui";
import { Inbox, Megaphone } from "lucide-react";
import { CampaignPeople } from "./CampaignPeople.js";
import { FromProspectList } from "./FromProspectList.js";
import { InstantlyCampaignSheet } from "./InstantlyCampaignSheet.js";
import { NewInstantlyCampaign } from "./NewInstantlyCampaign.js";
import { Instantly } from "./page.js";
import { SaveTemplateDialog } from "./SaveTemplateDialog.js";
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
/** For a host that shows the client's email campaigns on a page of its own too. */
export {
  CampaignPeople,
  CampaignsPanel,
  FromProspectList,
  Instantly,
  InstantlyCampaignSheet,
  MailboxesPanel,
  NewInstantlyCampaign,
  SaveTemplateDialog,
};
export type * from "./host.js";
export type {
  InstantlyCampaign,
  InstantlyMailbox,
  InstantlyState,
} from "./pro.js";
