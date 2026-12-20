import { defineIntegrationUI } from "@shipvoice/sdk-ui";
import { ArrowLeftRight } from "lucide-react";
import { SyncPanel } from "./panels.js";

export default defineIntegrationUI({
  id: "bigin",
  tabs: [{ id: "sync", label: "Sync", icon: ArrowLeftRight, Panel: SyncPanel }],
});
export { SyncPanel };
export type { Settings, SettingsChange } from "./panels.js";
