import { scopedApi } from "./api.js";
import type { HostActions } from "./actions.js";
import type { Host, Toast } from "./host.js";

export interface StandaloneHostOptions {
  /** Where the integration is served, such as '/instantly' (shipvoice_sdk.integrations.serve). */
  base: string;
  /** The integration's id, such as 'instantly'. */
  integration: string;
  /** A name for what the page is for; shown nowhere by the kit. */
  name?: string;
  /** Your app's own records, offered the same way ShipVoice Pro offers its own. */
  actions?: HostActions;
  toast?: Toast;
  fetch?: typeof fetch;
}

/**
 * A host for running an integration's page in any React app, against the
 * Python package served by shipvoice_sdk.integrations.serve. It has no
 * ShipVoice records, so a page leaves out what needs them unless 'actions'
 * gives your own.
 */
export function standaloneHost(options: StandaloneHostOptions): Host {
  const name = options.name ?? options.integration;
  const connection = {
    id: `${options.integration}_1`,
    integration: options.integration,
    name,
    status: "connected" as const,
    values: {},
  };
  return {
    project: { id: "local", name },
    connection,
    connections: [connection],
    api: scopedApi(`${options.base.replace(/\/+$/, "")}/x`, options.fetch),
    ...(options.actions ? { actions: options.actions } : {}),
    toast: options.toast ?? {
      success: (message) => console.info(message),
      error: (message) => console.error(message),
    },
  };
}
