import { useHostActions } from "@shipvoice/sdk-ui";

import type { TregActions, TregTool, TregUse } from "./host.js";

/** Every use, or every category. */
export const ALL = "all";

/** The host's Treg account. A host without one has no use for this page. */
export function useTreg(): TregActions {
  const { treg } = useHostActions();
  if (!treg) throw new Error("Treg's page needs its host's 'treg' action.");
  return treg;
}

export const USES: { id: TregUse; label: string; does: string }[] = [
  {
    id: "shipvoice_ai",
    label: "AI",
    does: "Calls any tool in the catalog when you ask it to.",
  },
  {
    id: "find_people",
    label: "Find people",
    does: "Searches with the tools picked for it on the Tools tab.",
  },
  {
    id: "x_lookup",
    label: "X lookup",
    does: "Looks up a new person who writes on X: their profile, company and role.",
  },
];

export const USE_LABEL: Record<TregUse, string> = {
  find_people: "Find people",
  x_lookup: "X lookup",
  shipvoice_ai: "AI",
};

/** Dollars as Treg bills them: cents to the hundredth below a dollar. */
export function usd(n: number): string {
  if (n === 0) return "$0";
  if (n < 0.01) return `$${n.toFixed(4)}`;
  return `$${n.toFixed(2)}`;
}

export function price(t: TregTool): string {
  return t.price_usd === null ? "Varies" : `${usd(t.price_usd)} a ${t.per}`;
}
