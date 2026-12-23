import type { ReactNode } from "react";
import type { HostActions } from "./actions.js";
import { IntegrationHost, type Connection, type Host, type HostApi } from "./host.js";

/** A request a page made through a fake host's api. */
export interface FakeCall {
  method: "GET" | "POST" | "PATCH" | "PUT" | "DELETE";
  path: string;
  body?: unknown;
}

export interface FakeHostOptions {
  connection?: Connection | null;
  connections?: Connection[];
  project?: Host["project"];
  /** Answers by "METHOD /path"; a request with no answer rejects. */
  responses?: Record<string, unknown>;
  /** The host actions the page is given; none unless set. */
  actions?: HostActions;
  canChange?: boolean;
  canAnswer?: boolean;
  timeZone?: string;
  Link?: Host["Link"];
  Frame?: Host["Frame"];
  ToolList?: Host["ToolList"];
  SignInApp?: Host["SignInApp"];
  useTab?: Host["useTab"];
  reconnect?: Host["reconnect"];
  connectionChanged?: Host["connectionChanged"];
}

export interface FakeHost extends Host {
  calls: FakeCall[];
  toasts: { kind: "success" | "error"; message: string; detail?: string }[];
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
    put: (path, body) => answer("PUT", path, body),
    delete: (path) => answer("DELETE", path),
  };
  const connection = options.connection === undefined ? sampleConnection : options.connection;
  return {
    project: options.project ?? { id: "proj_1", name: "Sample project" },
    connection,
    connections: options.connections ?? (connection ? [connection] : []),
    api,
    ...(options.actions ? { actions: options.actions } : {}),
    ...(options.canChange === undefined ? {} : { canChange: options.canChange }),
    ...(options.canAnswer === undefined ? {} : { canAnswer: options.canAnswer }),
    ...(options.timeZone ? { timeZone: options.timeZone } : {}),
    ...(options.Link ? { Link: options.Link } : {}),
    ...(options.ToolList ? { ToolList: options.ToolList } : {}),
    ...(options.SignInApp ? { SignInApp: options.SignInApp } : {}),
    ...(options.Frame ? { Frame: options.Frame } : {}),
    ...(options.useTab ? { useTab: options.useTab } : {}),
    ...(options.reconnect ? { reconnect: options.reconnect } : {}),
    ...(options.connectionChanged ? { connectionChanged: options.connectionChanged } : {}),
    toast: {
      success: (message) => toasts.push({ kind: "success", message }),
      error: (message, detail) =>
        toasts.push({ kind: "error", message, ...(detail ? { detail } : {}) }),
    },
    calls,
    toasts,
  };
}

/** Wrap a page in a fake host: render(<WithHost host={host}><Page /></WithHost>). */
export function WithHost({ host, children }: { host: Host; children: ReactNode }) {
  return <IntegrationHost value={host}>{children}</IntegrationHost>;
}
