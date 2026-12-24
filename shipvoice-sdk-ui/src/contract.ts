import type { ComponentType, ReactNode } from "react";

/** The contract line this package implements; a console accepts plugins on its own line. */
export const UI_CONTRACT_VERSION = "0.1";

const ID = /^[a-z][a-z0-9_]{0,39}$/;

/** What a connect form is given when an integration draws its own. */
export interface ConnectProps {
  /** Whether the dialog is showing; the console opens it from Connect and Replace. */
  open: boolean;
  onOpenChange: (open: boolean) => void;
  /** A connection is there already: this replaces it. */
  replacing?: boolean;
  /** The integration's mark, as the console draws it. */
  logo?: ReactNode;
  /** Call once the connection is saved; the console then shows the integration's page. */
  onConnected: () => void;
}

/** What a connector is given. */
export interface ConnectorProps {
  /** The integration's mark, as the console draws it. */
  logo?: ReactNode;
}

/** What a contact panel is given: the contact being viewed. */
export interface ContactPanelProps {
  contactId: string;
}

/**
 * One tab of the integration's page. The console draws the header and the tab strip,
 * with its own Tools tab first and Account last; a plugin's tabs sit between them,
 * so every integration page has the same shape and only the vendor's parts differ.
 */
export interface IntegrationTab {
  /** Lowercase, unique within the integration; also the tab's address. */
  readonly id: string;
  /** The tab's name, one or two words ('Pipelines', 'Sync'). */
  readonly label: string;
  /** A lucide icon, drawn before the label like the console's own tabs. */
  readonly icon?: ComponentType;
  /** What the tab shows, under the console's tab strip. */
  readonly Panel: ComponentType;
  /** A wide table: the panel takes all the width there is. */
  readonly wide?: boolean;
  /** The console draws the saved account under this panel, and has no Account tab of its own. */
  readonly account?: boolean;
}

/** What an integration's UI package default-exports. */
export interface IntegrationUI {
  /** The integration's id, the same as its Python package's ('bigin', 'attio'). */
  readonly id: string;
  /** The integration's own tabs, between the console's Tools and Account. */
  readonly tabs?: readonly IntegrationTab[];
  /** One sentence on what connecting brings, shown on the tabs before there is a connection. */
  readonly beforeConnecting?: string;
  /**
   * The whole page under the console's header, replacing its tabs. Only for an
   * integration whose page cannot be tabs; prefer tabs.
   */
  readonly Page?: ComponentType;
  /**
   * Drawn under the saved account, on the console's Account tab. An integration that keeps its
   * own connection, with no saved account, draws the whole tab.
   */
  readonly Account?: ComponentType;
  /** Replaces the console's standard connect form when present. */
  readonly Connect?: ComponentType<ConnectProps>;
  /**
   * What each person connects with their own account, such as their mailbox. The console draws it
   * under Connectors in Settings, so a role that never opens Integrations reaches it too.
   */
  readonly Connector?: ComponentType<ConnectorProps>;
  /** Drawn on a contact's page when present. */
  readonly ContactPanel?: ComponentType<ContactPanelProps>;
  readonly contract: typeof UI_CONTRACT_VERSION;
}

export type IntegrationUIInput = Omit<IntegrationUI, "contract">;

export class IntegrationUIError extends Error {
  override name = "IntegrationUIError";
}

/**
 * Declare an integration's UI. Default-export the result from the package's entry:
 *
 *   export default defineIntegrationUI({
 *     id: "bigin",
 *     tabs: [{ id: "pipelines", label: "Pipelines", Panel: Pipelines }],
 *   });
 */
export function defineIntegrationUI(ui: IntegrationUIInput): IntegrationUI {
  if (!ID.test(ui.id)) {
    throw new IntegrationUIError(
      `Integration id '${ui.id}' must be up to 40 lowercase letters, digits or underscores, starting with a letter.`,
    );
  }
  const tabs = ui.tabs ?? [];
  if (tabs.length === 0 && ui.Page === undefined && ui.Account === undefined) {
    throw new IntegrationUIError(`Integration '${ui.id}' needs tabs, a Page or an Account.`);
  }
  const seen = new Set<string>(["tools", "account"]);
  for (const tab of tabs) {
    if (!ID.test(tab.id) || seen.has(tab.id)) {
      throw new IntegrationUIError(
        `Integration '${ui.id}' has a tab '${tab.id}' that is not a fresh lowercase id ('tools' and 'account' are the console's).`,
      );
    }
    seen.add(tab.id);
  }
  return Object.freeze({ ...ui, tabs: Object.freeze([...tabs]), contract: UI_CONTRACT_VERSION });
}
