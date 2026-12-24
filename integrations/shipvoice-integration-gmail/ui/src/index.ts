import { defineIntegrationUI } from "@shipvoice/sdk-ui";
import { Gmail } from "./page.js";

export default defineIntegrationUI({ id: "gmail", Page: Gmail });
export { Gmail };
export type { Mailbox } from "./settings.js";
