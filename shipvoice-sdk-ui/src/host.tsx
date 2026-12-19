import { createContext, useContext, type ComponentType, type ReactNode } from "react";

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
  delete<T>(path: string): Promise<T>;
}

export interface Toast {
  success(message: string): void;
  error(message: string): void;
}

/**
 * The console's own parts a page may place anywhere. They run on the console's key,
 * test and disconnect flow, so a plugin's code never handles a secret.
 */
export interface Blocks {
  /** The saved account: its values (secrets as their last four), replace, test, disconnect. */
  Account: ComponentType;
  /** What the integration lets agents do, and which agents use each. */
  Tools: ComponentType;
}

/** Everything the console gives an integration's page. */
export interface Host {
  project: Project;
  connection: Connection | null;
  connections: readonly Connection[];
  api: HostApi;
  toast: Toast;
  blocks: Blocks;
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

export function useProject(): Project {
  return useHost("useProject").project;
}

export function useToast(): Toast {
  return useHost("useToast").toast;
}

/** The console's account block for this integration: drop it where the page wants it. */
export function AccountBlock() {
  const { Account } = useHost("AccountBlock").blocks;
  return <Account />;
}

/** The console's tools block for this integration. */
export function ToolsBlock() {
  const { Tools } = useHost("ToolsBlock").blocks;
  return <Tools />;
}
