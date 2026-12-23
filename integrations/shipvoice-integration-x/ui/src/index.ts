import { defineIntegrationUI } from "@shipvoice/sdk-ui";

import { PeopleInbox } from "./inbox.js";
import { Marketing } from "./marketing.js";
import { X } from "./page.js";
import { Posts } from "./posts.js";
import { Spending } from "./spending.js";

export default defineIntegrationUI({ id: "x", Page: X });
export { Marketing, PeopleInbox, Posts, Spending, X };
export type * from "./host.js";
