import { defineIntegrationUI } from "@shipvoice/sdk-ui";
import { LayoutDashboard, Settings2, Users } from "lucide-react";

import { LeadsPanel, OverviewPanel, SettingsPanel } from "./panels.js";

export default defineIntegrationUI({
  id: "meta_leads",
  beforeConnecting:
    "Connect Meta Lead Ads with a system user token to bring its leads into Prospects.",
  tabs: [
    {
      id: "overview",
      label: "Overview",
      icon: LayoutDashboard,
      Panel: OverviewPanel,
    },
    { id: "leads", label: "Leads", icon: Users, Panel: LeadsPanel, wide: true },
    {
      id: "settings",
      label: "Settings",
      icon: Settings2,
      Panel: SettingsPanel,
      account: true,
    },
  ],
});
export { LeadsPanel, OverviewPanel, SettingsPanel };
export type * from "./host.js";
