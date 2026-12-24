import { defineIntegrationUI } from "@shipvoice/sdk-ui";
import { Phone, ShoppingCart } from "lucide-react";

import { BuyNumber } from "./buy.js";
import { Numbers } from "./numbers.js";
import { TrunkRecording } from "./trunks.js";

export default defineIntegrationUI({
  id: "twilio",
  tabs: [
    { id: "numbers", label: "Phone numbers", icon: Phone, Panel: Numbers },
    { id: "buy", label: "Buy a number", icon: ShoppingCart, Panel: BuyNumber },
  ],
});
export { BuyNumber, Numbers, TrunkRecording };
export type * from "./host.js";
