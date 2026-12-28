import { createRoot } from "react-dom/client";

import { pollingSource, QueuePage, QueueProvider } from "../src/index.js";
import "./demo.css";

// shipvoice-sdk queue serve front-desk --seats 8
const SERVER = "http://127.0.0.1:8090";
const source = pollingSource(`${SERVER}/queue`);

createRoot(document.getElementById("root")!).render(
  <QueueProvider source={source}>
    <QueuePage serverUrl={SERVER} />
  </QueueProvider>,
);
