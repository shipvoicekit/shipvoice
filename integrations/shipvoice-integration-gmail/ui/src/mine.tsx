/**
 * A person's own mailboxes, drawn in their Settings: every role connects one,
 * and most roles never open Integrations.
 */
import { SignInApp, useHostActions } from "@shipvoice/sdk-ui";
import {
  Alert,
  AlertDescription,
  Button,
  Empty,
  EmptyContent,
  EmptyHeader,
  EmptyTitle,
  Spinner,
} from "@shipvoice/sdk-ui/kit";
import { useState } from "react";

import { Returned } from "./returned.js";
import { SettingsPanel } from "./settings.js";

export function Mine() {
  const api = useHostActions().teamMailboxes;
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  // Whether the Google app is set up; null while unknown.
  const [appReady, setAppReady] = useState<boolean | null>(null);
  if (!api) return null;

  async function connect(): Promise<void> {
    if (!api?.connect) return;
    setBusy(true);
    setProblem(null);
    try {
      window.location.assign(await api.connect());
    } catch (e) {
      setProblem(
        e instanceof Error ? e.message : "Google sign-in could not start.",
      );
      setBusy(false);
    }
  }

  const button = (label: string) => (
    <Button
      variant={label === "Connect a Gmail" ? "default" : "outline"}
      className={label === "Connect a Gmail" ? undefined : "self-start"}
      disabled={busy || appReady === false}
      onClick={() => void connect()}
    >
      {busy && <Spinner data-icon="inline-start" />}
      {label}
    </Button>
  );

  return (
    <div className="flex flex-col gap-4">
      <Returned />
      {problem && (
        <Alert variant="destructive">
          <AlertDescription>{problem}</AlertDescription>
        </Alert>
      )}
      <SignInApp app="google" onReady={setAppReady} quietWhenReady />
      <SettingsPanel
        mine
        empty={
          <Empty className="border border-dashed">
            <EmptyHeader>
              <EmptyTitle>You have no mailbox here yet</EmptyTitle>
            </EmptyHeader>
            <EmptyContent>{button("Connect a Gmail")}</EmptyContent>
          </Empty>
        }
      >
        {button("Connect another Gmail")}
      </SettingsPanel>
    </div>
  );
}
