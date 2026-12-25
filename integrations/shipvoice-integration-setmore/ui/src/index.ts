import { defineIntegrationUI } from "@shipvoice/sdk-ui";
import { BellRing } from "lucide-react";

import { RemindersPanel } from "./panels.js";

export default defineIntegrationUI({
  id: "setmore",
  tabs: [
    {
      id: "reminders",
      label: "Reminders",
      icon: BellRing,
      Panel: RemindersPanel,
    },
  ],
});
export { RemindersPanel };
export type * from "./host.js";
