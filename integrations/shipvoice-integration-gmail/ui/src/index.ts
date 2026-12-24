import { defineIntegrationUI } from "@shipvoice/sdk-ui";
import { Connector } from "./connector.js";
import { Gmail } from "./page.js";

export default defineIntegrationUI({ id: "gmail", Page: Gmail, Connector });
export { Gmail };
export type { Mailbox } from "./settings.js";
