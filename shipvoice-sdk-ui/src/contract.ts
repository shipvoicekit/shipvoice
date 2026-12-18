import type { ComponentType } from "react";

/** The contract line this package implements; a console accepts plugins on its own line. */
export const UI_CONTRACT_VERSION = "0.1";

const ID = /^[a-z][a-z0-9_]{1,39}$/;

/** What a connect form is given when an integration draws its own. */
export interface ConnectProps {
  /** Call once the connection is saved; the console then shows the integration's page. */
  onConnected: () => void;
}

/** What a contact panel is given: the contact being viewed. */
export interface ContactPanelProps {
  contactId: string;
}

/** What an integration's UI package default-exports. */
export interface IntegrationUI {
  /** The integration's id, the same as its Python package's ('bigin', 'attio'). */
  readonly id: string;
  /** The whole integration page, under the console's header. */
  readonly Page: ComponentType;
  /** Replaces the console's standard connect form when present. */
  readonly Connect?: ComponentType<ConnectProps>;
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
 *   export default defineIntegrationUI({ id: "bigin", Page: BiginPage });
 */
export function defineIntegrationUI(ui: IntegrationUIInput): IntegrationUI {
  if (!ID.test(ui.id)) {
    throw new IntegrationUIError(
      `Integration id '${ui.id}' must be 2 to 40 lowercase letters, digits or underscores, starting with a letter.`,
    );
  }
  if (typeof ui.Page !== "function" && typeof ui.Page !== "object") {
    throw new IntegrationUIError(`Integration '${ui.id}' needs a Page component.`);
  }
  return Object.freeze({ ...ui, contract: UI_CONTRACT_VERSION });
}
