import { defineIntegrationUI } from "@shipvoice/sdk-ui";

import { WhoAnswers } from "./answering.js";

export default defineIntegrationUI({ id: "photon", Account: WhoAnswers });
export { WhoAnswers };
export type * from "./host.js";
