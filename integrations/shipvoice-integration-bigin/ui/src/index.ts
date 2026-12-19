import { defineIntegrationUI } from "@shipvoice/sdk-ui";
import { ArrowLeftRight, History } from "lucide-react";
import { ActivityPanel, SyncPanel } from "./panels.js";

export default defineIntegrationUI({
  id: "bigin",
  tabs: [
    { id: "sync", label: "Sync", icon: ArrowLeftRight, Panel: SyncPanel },
    { id: "activity", label: "Activity", icon: History, Panel: ActivityPanel },
  ],
});
export { ActivityPanel, SyncPanel };
export type { Activity, Overview, Pipelines } from "./panels.js";
