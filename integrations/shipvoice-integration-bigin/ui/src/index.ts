import { defineIntegrationUI } from "@shipvoice/sdk-ui";
import { LayoutDashboard, Settings2 } from "lucide-react";
import { OverviewPanel } from "./overview.js";
import { SetupPanel } from "./panels.js";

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
      id: "setup",
      label: "Setup",
      icon: Settings2,
      Panel: SetupPanel,
      account: true,
    },
  ],
});
export { OverviewPanel, SetupPanel };
export type { Overview } from "./overview.js";
export type { Settings, SettingsChange } from "./panels.js";
