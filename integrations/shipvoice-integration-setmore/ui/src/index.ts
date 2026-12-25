import { defineIntegrationUI } from "@shipvoice/sdk-ui";
import { LayoutDashboard, Settings2 } from "lucide-react";

import { OverviewPanel, SettingsPanel } from "./panels.js";

export default defineIntegrationUI({
  id: "setmore",
  tabs: [
    {
      id: "overview",
      label: "Overview",
      icon: LayoutDashboard,
      Panel: OverviewPanel,
    },
    {
      id: "settings",
      label: "Settings",
      icon: Settings2,
      Panel: SettingsPanel,
      account: true,
    },
  ],
});
export { OverviewPanel, SettingsPanel };
export type * from "./host.js";
