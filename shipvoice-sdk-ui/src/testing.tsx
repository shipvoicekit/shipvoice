import type { ReactNode } from "react";
import { IntegrationHost, type Connection, type Host, type HostApi } from "./host.js";

/** A request a page made through a fake host's api. */
export interface FakeCall {
  method: "GET" | "POST" | "PATCH" | "PUT" | "DELETE";
  path: string;
  /** Set when the call went to the project's routes (useProjectApi), not the integration's. */
  on?: "project";
  body?: unknown;
}

export interface FakeHostOptions {
  connection?: Connection | null;
  connections?: Connection[];
  project?: Host["project"];
  /**
   * Answers by "METHOD /path", or "METHOD project:/path" for the project's routes;
   * a request with no answer rejects.
   */
  responses?: Record<string, unknown>;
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
  function answer<T>(
    method: FakeCall["method"],
    path: string,
    body?: unknown,
    on?: "project",
  ): Promise<T> {
    const call: FakeCall = body === undefined ? { method, path } : { method, path, body };
    calls.push(on ? { ...call, on } : call);
    const key = on ? `${method} project:${path}` : `${method} ${path}`;
    return key in responses
      ? Promise.resolve(responses[key] as T)
      : Promise.reject(new Error(`fakeHost has no answer for ${key}`));
  }
  const api: HostApi = {
    get: (path) => answer("GET", path),
    post: (path, body) => answer("POST", path, body),
    patch: (path, body) => answer("PATCH", path, body),
    put: (path, body) => answer("PUT", path, body),
    delete: (path) => answer("DELETE", path),
  };
  const projectApi: HostApi = {
    get: (path) => answer("GET", path, undefined, "project"),
    post: (path, body) => answer("POST", path, body, "project"),
    patch: (path, body) => answer("PATCH", path, body, "project"),
    put: (path, body) => answer("PUT", path, body, "project"),
    delete: (path) => answer("DELETE", path, undefined, "project"),
  };
  const connection = options.connection === undefined ? sampleConnection : options.connection;
  return {
    project: options.project ?? { id: "proj_1", name: "Sample project" },
    connection,
    connections: options.connections ?? (connection ? [connection] : []),
    api,
    projectApi,
    toast: {
      success: (message) => toasts.push({ kind: "success", message }),
      error: (message) => toasts.push({ kind: "error", message }),
    },
    calls,
    toasts,
  };
}

/** Wrap a page in a fake host: render(<WithHost host={host}><Page /></WithHost>). */
export function WithHost({ host, children }: { host: Host; children: ReactNode }) {
  return <IntegrationHost value={host}>{children}</IntegrationHost>;
}
