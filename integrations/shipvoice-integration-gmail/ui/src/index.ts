import { defineIntegrationUI } from "@shipvoice/sdk-ui";
import { Mine } from "./mine.js";
import { Gmail } from "./page.js";

export default defineIntegrationUI({ id: "gmail", Page: Gmail, Mine });
export { Gmail };
export type { Mailbox } from "./settings.js";
