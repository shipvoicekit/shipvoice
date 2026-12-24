import { defineIntegrationUI } from "@shipvoice/sdk-ui";
import { alertTabs } from "@shipvoice/sdk-ui/alerts";

import { ConnectSlack } from "./connect.js";

export default defineIntegrationUI({
  id: "slack",
  tabs: alertTabs("slack", "Slack"),
  Connect: ConnectSlack,
});
export { ConnectSlack };
