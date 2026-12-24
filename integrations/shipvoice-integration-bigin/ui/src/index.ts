import { defineIntegrationUI } from "@shipvoice/sdk-ui";
import { LayoutDashboard, Settings2 } from "lucide-react";
import { OverviewPanel } from "./overview.js";
import { SettingsPanel } from "./panels.js";

export default defineIntegrationUI({
  id: "bigin",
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
export type { Overview } from "./overview.js";
export type { Settings, SettingsChange } from "./panels.js";
