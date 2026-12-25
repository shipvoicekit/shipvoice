import { defineIntegrationUI } from "@shipvoice/sdk-ui";
import { LayoutDashboard, Settings2 } from "lucide-react";

import { OverviewPanel } from "./overview.js";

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
      // Only the account, which the host draws.
      id: "settings",
      label: "Settings",
      icon: Settings2,
      Panel: () => null,
      account: true,
    },
  ],
});
export { OverviewPanel };
export type * from "./host.js";
