import { useHostActions } from "@shipvoice/sdk-ui";
import { useState } from "react";

/** Starts the reader's own Google sign-in, and says why when it cannot. */
export function useConnect() {
  const start = useHostActions().teamMailboxes?.connect;
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);

  /** Whether the browser is on its way to Google. */
  async function connect(): Promise<boolean> {
    if (!start) return false;
    setBusy(true);
    setProblem(null);
    try {
      window.location.assign(await start());
      return true;
    } catch (e) {
      setProblem(
        e instanceof Error ? e.message : "Google sign-in could not start.",
      );
      setBusy(false);
      return false;
    }
  }
  return { busy, problem, connect };
}
