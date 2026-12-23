import { defineIntegrationUI } from "@shipvoice/sdk-ui";

import { Treg } from "./page.js";

export default defineIntegrationUI({ id: "treg", Page: Treg });
export { Treg };
export type * from "./host.js";
