// The Chrome engine: the SDK in a headless Chrome page. This process starts Chrome and
// carries the contract between Python and the page, through Chrome's own pipe: no port opens.
//   node chrome.mjs <folder with node_modules> <chrome binary>
import { spawn } from "node:child_process";
import { mkdtempSync, readFileSync, rmSync } from "node:fs";
import { createRequire } from "node:module";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { readFrames, sendAudio, sendEvent } from "./wire.mjs";

const [, , parts, chrome] = process.argv;
const require = createRequire(path.join(path.resolve(parts), "index.cjs"));
const here = path.dirname(fileURLToPath(import.meta.url));
const local = (name) => readFileSync(path.join(here, name));

// The page is never served: Chrome asks for these addresses and gets the files over the pipe.
// localhost makes it a secure page, which audio worklets need.
const ORIGIN = "http://localhost";
const FILES = {
  "/": ["text/html", Buffer.from('<!doctype html><script src="/sdk.js"></script><script type="module" src="/page.mjs"></script>')],
  "/sdk.js": ["text/javascript", readFileSync(require.resolve("@cloudflare/realtimekit/inlined"))],
  "/page.mjs": ["text/javascript", local("page.mjs")],
  "/meeting.mjs": ["text/javascript", local("meeting.mjs")],
  "/worklet.js": ["text/javascript", local("worklet.js")],
};

const profile = mkdtempSync(path.join(os.tmpdir(), "shipvoice-chrome-"));
const flags = [
  "--headless=new",
  "--remote-debugging-pipe",
  `--user-data-dir=${profile}`,
  "--autoplay-policy=no-user-gesture-required",
  "--disable-background-timer-throttling",
  "--disable-backgrounding-occluded-windows",
  "--disable-renderer-backgrounding",
  "--disable-extensions",
  "--mute-audio",
  "--log-level=3", // only what stops it
  "--no-first-run",
  "--no-default-browser-check",
];
// Chrome's sandbox refuses to start as root, which is how most containers run
if (process.getuid?.() === 0) flags.push("--no-sandbox");
const browser = spawn(chrome, [...flags, "about:blank"], {
  stdio: ["ignore", "ignore", "inherit", "pipe", "pipe"],
  detached: true, // its own process group, so quit() can stop Chrome's helpers too
});

let quitting = false;
function quit() {
  if (quitting) return;
  quitting = true;
  const stop = (signal) => {
    try {
      process.kill(-browser.pid, signal); // Chrome and its helper processes
    } catch {} // already gone
  };
  const done = () => {
    stop("SIGKILL");
    try {
      rmSync(profile, { recursive: true, force: true, maxRetries: 10, retryDelay: 50 });
    } catch (e) {
      console.error(`could not delete ${profile}: ${e.code}`);
    }
    process.exit(0);
  };
  if (browser.exitCode !== null || browser.pid === undefined) return done();
  browser.once("exit", done);
  stop("SIGTERM");
  setTimeout(done, 1500);
}

function crashed(message) {
  if (quitting) return;
  sendEvent({ type: "error", message });
  sendEvent({ type: "left", reason: "failed" });
  quit();
}
browser.on("error", (e) => crashed(`Chrome did not start: ${e.message}`));
browser.on("exit", (code) => crashed(`Chrome stopped (exit code ${code})`));

// -- Chrome's DevTools protocol, JSON split by zero bytes ------------------------------------

let lastId = 0;
const waiting = new Map();
const listeners = {};

function call(method, params = {}, sessionId) {
  const id = ++lastId;
  browser.stdio[3].write(JSON.stringify({ id, method, params, sessionId }) + "\0");
  return new Promise((resolve, reject) => waiting.set(id, { resolve, reject }));
}
browser.stdio[3].on("error", () => {});

let rest = [];
browser.stdio[4].on("data", (chunk) => {
  let from = 0;
  for (let end; (end = chunk.indexOf(0, from)) !== -1; from = end + 1) {
    const message = JSON.parse(Buffer.concat([...rest, chunk.subarray(from, end)]).toString());
    rest = [];
    if (message.id) {
      const { resolve, reject } = waiting.get(message.id);
      waiting.delete(message.id);
      if (message.error) reject(new Error(message.error.message));
      else resolve(message.result);
    } else listeners[message.method]?.(message.params);
  }
  if (from < chunk.length) rest.push(chunk.subarray(from));
});

// -- the page --------------------------------------------------------------------------------

let page;
const evaluate = (expression) =>
  call("Runtime.evaluate", { expression }, page).catch((e) => console.error("page:", e.message));
const pageCommand = (c) => evaluate(`command(${JSON.stringify(c)})`);

listeners["Fetch.requestPaused"] = ({ requestId, request }) => {
  const file = FILES[new URL(request.url).pathname];
  call(
    "Fetch.fulfillRequest",
    file
      ? { requestId, responseCode: 200, responseHeaders: [{ name: "Content-Type", value: file[0] }], body: file[1].toString("base64") }
      : { requestId, responseCode: 404 },
    page,
  ).catch(() => {});
};
listeners["Runtime.bindingCalled"] = ({ name, payload }) => {
  if (name === "toEngineAudio") {
    const at = payload.indexOf(" ");
    sendAudio(payload.slice(0, at), Buffer.from(payload.slice(at + 1), "base64"));
    return;
  }
  const event = JSON.parse(payload);
  sendEvent(event);
  if (event.type === "left") setTimeout(quit, 100);
};
listeners["Runtime.consoleAPICalled"] = ({ type, args }) => {
  if (type === "error") console.error("page:", ...args.map((a) => a.value ?? a.description));
};
listeners["Inspector.targetCrashed"] = () => crashed("the Chrome page crashed");

async function open() {
  const { targetId } = await call("Target.createTarget", { url: "about:blank" });
  page = (await call("Target.attachToTarget", { targetId, flatten: true })).sessionId;
  await call("Runtime.enable", {}, page);
  await call("Inspector.enable", {}, page);
  for (const name of ["toEngine", "toEngineAudio"]) await call("Runtime.addBinding", { name }, page);
  await call("Fetch.enable", { patterns: [{ urlPattern: `${ORIGIN}/*` }] }, page);
  await call("Page.navigate", { url: `${ORIGIN}/` }, page);
}

process.on("SIGTERM", () => pageCommand({ type: "leave" }));

readFrames({
  onCommand: pageCommand,
  onAudio: (pcm) => evaluate(`play("${pcm.toString("base64")}")`),
  onEnd: () => {
    setTimeout(quit, 2000);
    pageCommand({ type: "leave" });
  },
});
open().catch((e) => crashed(e.message)); // the page itself sends "ready"
