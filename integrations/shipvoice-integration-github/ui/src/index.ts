import { defineIntegrationUI } from "@shipvoice/sdk-ui";
import { Zap } from "lucide-react";

import { ConnectGithub } from "./connect.js";
import { Triggers, Webhook } from "./panels.js";

export default defineIntegrationUI({
  id: "github",
  tabs: [{ id: "triggers", label: "Triggers", icon: Zap, Panel: Triggers }],
  Account: Webhook,
  Connect: ConnectGithub,
});
export { ConnectGithub, Triggers, Webhook };
export type * from "./host.js";
