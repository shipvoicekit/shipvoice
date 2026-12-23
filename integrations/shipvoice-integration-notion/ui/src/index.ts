import { defineIntegrationUI } from "@shipvoice/sdk-ui";
import { BookOpen, Search } from "lucide-react";

import { GuestTip, KnowledgePanel, TryPanel } from "./panels.js";

export default defineIntegrationUI({
  id: "notion",
  beforeConnecting:
    "Sign in to Notion first, then pick the pages agents may read.",
  tabs: [
    {
      id: "knowledge",
      label: "Knowledge",
      icon: BookOpen,
      Panel: KnowledgePanel,
    },
    { id: "try", label: "Try it", icon: Search, Panel: TryPanel },
  ],
  Account: GuestTip,
});
export { GuestTip, KnowledgePanel, TryPanel };
export type * from "./host.js";
