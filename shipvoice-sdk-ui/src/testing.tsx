import type { ReactNode } from "react";
import { IntegrationHost, type Connection, type Host, type HostApi } from "./host";

/** A request a page made through a fake host's api. */
export interface FakeCall {
  method: "GET" | "POST" | "PATCH" | "DELETE";
  path: string;
  body?: unknown;
}

export interface FakeHostOptions {
  connection?: Connection | null;
  connections?: Connection[];
  project?: Host["project"];
  /** Answers by "METHOD /path"; a request with no answer rejects. */
  responses?: Record<string, unknown>;
  /** Stand-ins for the console's blocks; by default each renders a labelled region. */
  blocks?: Partial<Host["blocks"]>;
}

export interface FakeHost extends Host {
  calls: FakeCall[];
  toasts: { kind: "success" | "error"; message: string }[];
}

export const sampleConnection: Connection = {
  id: "conn_1",
  integration: "example",
  name: "Example",
  status: "connected",
  values: {},
};

/** A host for a plugin's own tests: canned answers, and a record of every call and toast. */
export function fakeHost(options: FakeHostOptions = {}): FakeHost {
  const calls: FakeCall[] = [];
  const toasts: FakeHost["toasts"] = [];
  const responses = options.responses ?? {};
  function answer<T>(method: FakeCall["method"], path: string, body?: unknown): Promise<T> {
    calls.push(body === undefined ? { method, path } : { method, path, body });
    const key = `${method} ${path}`;
    return key in responses
      ? Promise.resolve(responses[key] as T)
      : Promise.reject(new Error(`fakeHost has no answer for ${key}`));
  }
  const api: HostApi = {
    get: (path) => answer("GET", path),
    post: (path, body) => answer("POST", path, body),
    patch: (path, body) => answer("PATCH", path, body),
    delete: (path) => answer("DELETE", path),
  };
  const connection = options.connection === undefined ? sampleConnection : options.connection;
  return {
    project: options.project ?? { id: "proj_1", name: "Sample project" },
    connection,
    connections: options.connections ?? (connection ? [connection] : []),
    api,
    toast: {
      success: (message) => toasts.push({ kind: "success", message }),
      error: (message) => toasts.push({ kind: "error", message }),
    },
    blocks: {
      Account: options.blocks?.Account ?? FakeAccount,
      Tools: options.blocks?.Tools ?? FakeTools,
    },
    calls,
    toasts,
  };
}

function FakeAccount() {
  return <section aria-label="Account" />;
}

function FakeTools() {
  return <section aria-label="Tools" />;
}

/** Wrap a page in a fake host: render(<WithHost host={host}><Page /></WithHost>). */
export function WithHost({ host, children }: { host: Host; children: ReactNode }) {
  return <IntegrationHost value={host}>{children}</IntegrationHost>;
}
