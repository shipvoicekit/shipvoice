import { defineIntegrationUI } from "@shipvoice/sdk-ui";
import { Page } from "./Page";

export default defineIntegrationUI({ id: "bigin", Page });
export { Page };
export type { Activity, Overview, Pipelines } from "./Page";
