import { defineIntegrationUI } from "@shipvoice/sdk-ui";
import { alertTabs } from "@shipvoice/sdk-ui/alerts";

import { ConnectTeams } from "./connect.js";

export default defineIntegrationUI({
  id: "teams",
  tabs: alertTabs("teams", "Teams"),
  Connect: ConnectTeams,
});
export { ConnectTeams };
