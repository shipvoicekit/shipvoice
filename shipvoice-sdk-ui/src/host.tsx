import {
  createContext,
  useContext,
  type ComponentType,
  type MouseEvent,
  type ReactNode,
} from "react";
import type { HostActions } from "./actions.js";
import type { PageFrameProps } from "./page.js";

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
  /** The detail is drawn under the message, on a host that has room for it. */
  error(message: string, detail?: string): void;
}

/** One of the host's own records or pages, for a link to it. */
export type HostPlace =
  | { contact: string }
  | { prospect: string }
  | { agent: string }
  | { alert: string }
  | "alerts"
  | "knowledge";

export interface HostLinkProps {
  to: HostPlace;
  className?: string;
  onClick?: (e: MouseEvent) => void;
  children: ReactNode;
}

export interface ReadFailureProps {
  /** What the call failed with. */
  error: unknown;
  /** What was being read, such as 'Posts'. */
  subject: string;
  /** What still works meanwhile. */
  children?: ReactNode;
}

/** One tool an integration gives agents, as the host's Tools list shows it. */
export interface ProvidedTool {
  /** The name an agent calls it by. */
  id: string;
  name: string;
  does: string;
  /** 'read' or 'write'. */
  access: string;
  /** 'agent' when an agent that picks it calls it, 'every_call' when it runs on each call. */
  runs: string;
  params: { name: string; type: string; does: string; required: boolean }[];
  /** Listed, but not built yet. */
  planned: boolean;
  /** The service charges per use on the client's own account. */
  billed: boolean;
  /** Who uses it. */
  agents: { id: string; name: string }[];
}

export interface ToolListProps {
  tools: readonly ProvidedTool[];
}

export interface SignInAppProps {
  /** Whose app: people sign in through one the host keeps for everyone. */
  app: "google";
  /** Whether people may sign in through it; null while that is not known. */
  onReady: (ready: boolean | null) => void;
  /** Draw nothing once it is set up. */
  quietWhenReady?: boolean;
  /** Draw it as a card of its own; nothing for someone who does not set it up. */
  card?: boolean;
}

/** Everything the console gives an integration's page. */
export interface Host {
  project: Project;
  connection: Connection | null;
  connections: readonly Connection[];
  api: HostApi;
  /**
   * What the page may ask the host for beyond its own routes; see HostActions.
   * Absent on a host that offers none, such as a page run without Pro.
   */
  actions?: HostActions;
  toast: Toast;
  /** Whether the signed-in person may change settings; true when the host does not say. */
  canChange?: boolean;
  /** Whether they may answer people and decide drafts; as canChange when the host does not say. */
  canAnswer?: boolean;
  /** The time zone the host shows times in; the browser's own when the host does not say. */
  timeZone?: string;
  /** How the host links to its own records; a page without one shows plain text. */
  Link?: ComponentType<HostLinkProps>;
  /** How the host says a page could not be read. */
  ReadFailure?: ComponentType<ReadFailureProps>;
  /** The host's list of tools, each as an agent sees it. */
  ToolList?: ComponentType<ToolListProps>;
  /** The host's step that sets up the app people sign in through. */
  SignInApp?: ComponentType<SignInAppProps>;
  /** The host's header and tab strip around a page that draws all of itself. */
  Frame?: ComponentType<PageFrameProps>;
  /** A hook for such a page's open tab, kept in the host's address. */
  useTab?: (first: string) => [string, (id: string) => void];
  /** Opens the integration's connect dialog again, to replace the connection. */
  reconnect?: () => void;
  /** Tells the host the connection was made, replaced or removed on this page. */
  connectionChanged?: () => void;
}

const noop = (): void => undefined;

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

const NO_ACTIONS: HostActions = Object.freeze({});

/** What the host offers beyond the page's own routes. Each action may be missing. */
export function useHostActions(): HostActions {
  // The same object every render, so a page can depend on it.
  return useHost("useHostActions").actions ?? NO_ACTIONS;
}

export function useProject(): Project {
  return useHost("useProject").project;
}

export function useToast(): Toast {
  return useHost("useToast").toast;
}

/** Whether the signed-in person may change settings here. */
export function useCanChange(): boolean {
  return useHost("useCanChange").canChange ?? true;
}

/** Whether the signed-in person may answer people and decide drafts here. */
export function useCanAnswer(): boolean {
  const { canAnswer, canChange = true } = useHost("useCanAnswer");
  return canAnswer ?? canChange;
}

/** The host's part of a connection this page keeps itself: its dialog, and word of a change. */
export function useConnecting(): { reconnect: () => void; connectionChanged: () => void } {
  const { reconnect = noop, connectionChanged = noop } = useHost("useConnecting");
  return { reconnect, connectionChanged };
}

/** For PageFrame and usePageTab, which a page uses instead. */
export function useFrame(): Pick<Host, "Frame" | "useTab"> {
  return useHost("PageFrame");
}

/** The time zone to show times in. */
export function useTimeZone(): string {
  return useHost("useTimeZone").timeZone ?? Intl.DateTimeFormat().resolvedOptions().timeZone;
}

const MOMENT: Intl.DateTimeFormatOptions = {
  month: "short",
  day: "numeric",
  hour: "numeric",
  minute: "2-digit",
};

/** Writes an instant ('Dec 23, 3:00 PM') in the host's time zone. */
export function useWhen(options: Intl.DateTimeFormatOptions = MOMENT): (iso: string) => string {
  const timeZone = useTimeZone();
  return (iso) => new Date(iso).toLocaleString(undefined, { timeZone, ...options });
}

/** How long ago an instant was, in the browser's words ('2 hours ago', 'yesterday'). */
export function ago(at: string, now = Date.now()): string {
  const seconds = Math.round((new Date(at).getTime() - now) / 1000);
  const fmt = new Intl.RelativeTimeFormat(undefined, { numeric: "auto" });
  const units: [Intl.RelativeTimeFormatUnit, number][] = [
    ["day", 86_400],
    ["hour", 3_600],
    ["minute", 60],
  ];
  for (const [unit, size] of units) {
    if (Math.abs(seconds) >= size) return fmt.format(Math.round(seconds / size), unit);
  }
  return fmt.format(0, "minute");
}

/** Why a call failed, in the server's words; the fallback when it never answered. */
export function reasonOf(error: unknown, fallback: string): string {
  return error instanceof Error && "status" in error && error.message ? error.message : fallback;
}

/** A link to one of the host's records, or its words alone when the host has no such page. */
export function HostLink(props: HostLinkProps) {
  const { Link } = useHost("HostLink");
  return Link ? <Link {...props} /> : <span className={props.className}>{props.children}</span>;
}

/** Says something could not be read, the way the host says it. */
export function ReadFailure(props: ReadFailureProps) {
  const { ReadFailure: Drawn } = useHost("ReadFailure");
  if (Drawn) return <Drawn {...props} />;
  return (
    <p role="alert">
      {props.subject} could not be read. {props.children}
    </p>
  );
}

/** The tools an integration gives agents, the way the host lists them. */
export function ToolList({ tools }: ToolListProps) {
  const { ToolList: Drawn } = useHost("ToolList");
  if (Drawn) return <Drawn tools={tools} />;
  return (
    <ul>
      {tools.map((t) => (
        <li key={t.id}>
          <code>{t.id}</code> {t.does}
        </li>
      ))}
    </ul>
  );
}

/** The host's sign-in app, set up where people sign in; nothing on a host that keeps none. */
export function SignInApp(props: SignInAppProps) {
  const { SignInApp: Drawn } = useHost("SignInApp");
  return Drawn ? <Drawn {...props} /> : null;
}
