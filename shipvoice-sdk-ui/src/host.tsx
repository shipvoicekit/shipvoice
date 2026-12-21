import { createContext, useContext, type ReactNode } from "react";

/** The project the console has open. */
export interface Project {
  id: string;
  name: string;
}

/** One saved connection. Secret values never reach the browser; only their presence does. */
export interface Connection {
  id: string;
  integration: string;
  name: string;
  status: "connected" | "error" | "disconnected";
  /** Non-secret field values by key; a secret field reads as null when it is set. */
  values: Readonly<Record<string, string | null>>;
}

/** Calls to this integration's own routes. Paths are relative to them, such as '/pipelines'. */
export interface HostApi {
  get<T>(path: string): Promise<T>;
  post<T>(path: string, body?: unknown): Promise<T>;
  patch<T>(path: string, body?: unknown): Promise<T>;
  put<T>(path: string, body?: unknown): Promise<T>;
  delete<T>(path: string): Promise<T>;
}

export interface Toast {
  success(message: string): void;
  error(message: string): void;
}

/** Everything the console gives an integration's page. */
export interface Host {
  project: Project;
  connection: Connection | null;
  connections: readonly Connection[];
  api: HostApi;
  /**
   * ShipVoice Pro's own routes, under '/api/v1', as the signed-in person: for a
   * page that shows what Pro keeps for the integration, such as Gmail's
   * mailboxes or the contacts an Instantly campaign takes. Absent on a console
   * from before 0.1.2.
   */
  consoleApi?: HostApi;
  toast: Toast;
}

const HostContext = createContext<Host | null>(null);

/** The console wraps each integration page in this. Plugins use the hooks, never this. */
export function IntegrationHost({ value, children }: { value: Host; children: ReactNode }) {
  return <HostContext.Provider value={value}>{children}</HostContext.Provider>;
}

function useHost(hook: string): Host {
  const host = useContext(HostContext);
  if (host === null) {
    throw new Error(`${hook}() works only inside a ShipVoice console page (or a test's fakeHost).`);
  }
  return host;
}

/** The connection this page is for, or null before one is saved. */
export function useConnection(): Connection | null {
  return useHost("useConnection").connection;
}

/** Every connection of this integration in the project. */
export function useConnections(): readonly Connection[] {
  return useHost("useConnections").connections;
}

/** Calls to this integration's own routes on the Control Plane. */
export function useHostApi(): HostApi {
  return useHost("useHostApi").api;
}

/** ShipVoice Pro's own routes; see Host.consoleApi. */
export function useConsoleApi(): HostApi {
  const api = useHost("useConsoleApi").consoleApi;
  if (api === undefined) {
    throw new Error("This console does not give pages its own routes. Update ShipVoice Pro.");
  }
  return api;
}

export function useProject(): Project {
  return useHost("useProject").project;
}

export function useToast(): Toast {
  return useHost("useToast").toast;
}
