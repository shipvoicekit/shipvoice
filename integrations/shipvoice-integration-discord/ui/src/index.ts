import { defineIntegrationUI } from "@shipvoice/sdk-ui";
import { alertTabs } from "@shipvoice/sdk-ui/alerts";

import { ConnectDiscord } from "./connect.js";

export default defineIntegrationUI({
  id: "discord",
  tabs: alertTabs("discord", "Discord"),
  Connect: ConnectDiscord,
});
export { ConnectDiscord };
