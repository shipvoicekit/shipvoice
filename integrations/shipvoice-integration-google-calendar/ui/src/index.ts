import { defineIntegrationUI } from "@shipvoice/sdk-ui";

import { GoogleCalendar } from "./page.js";

export default defineIntegrationUI({
  id: "google_calendar",
  Page: GoogleCalendar,
});
export { GoogleCalendar };
export type * from "./host.js";
