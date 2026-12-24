import { PageFrame, usePageTab, useProject } from "@shipvoice/sdk-ui";
import {
  Chip,
  Alert,
  AlertDescription,
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
  Button,
  Empty,
  EmptyDescription,
  EmptyHeader,
  EmptyTitle,
  Skeleton,
} from "@shipvoice/sdk-ui/kit";
import { useEffect, useState } from "react";

import { Calls } from "./calls.js";
import { ConnectDialog } from "./connect.js";
import { Overview } from "./overview.js";
import { SettingsTab } from "./settings.js";
import { Tools } from "./tools.js";
import type { TregState } from "./host.js";
import { useTreg } from "./parts.js";

const TABS = [
  { id: "overview", label: "Overview" },
  { id: "calls", label: "Calls" },
  { id: "tools", label: "Tools" },
  { id: "settings", label: "Settings" },
];

/**
 * Treg on one client: the balance Treg reports and what each use spent, every
 * call, the catalog with the tools that are on, and the token and its limits.
 */
export function Treg() {
  const { name: projectName } = useProject();
  const treg = useTreg();
  const [shown, setTab] = usePageTab([
    "overview",
    "calls",
    "tools",
    "settings",
  ]);
  const [state, setState] = useState<TregState | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [connecting, setConnecting] = useState(false);
  const [leaving, setLeaving] = useState(false);

  useEffect(() => {
    let live = true;
    treg
      .read()
      .then((value) => live && setState(value))
      .catch(() => live && setProblem("Treg could not be read."));
    return () => {
      live = false;
    };
  }, []);

  const connected = state?.connected ?? false;

  async function act(
    key: string,
    run: () => Promise<void>,
    failed: string,
  ): Promise<void> {
    setBusy(key);
    setProblem(null);
    try {
      await run();
    } catch (e) {
      setProblem(e instanceof Error ? e.message : failed);
    } finally {
      setBusy(null);
    }
  }

  const leave = (): Promise<void> =>
    act(
      "leave",
      async () => {
        await treg.disconnect();
        if (state)
          setState({
            ...state,
            connected: false,
            token_last4: null,
            balance_usd: null,
          });
        setLeaving(false);
      },
      "Treg could not be disconnected.",
    );

  return (
    <PageFrame
      name="Treg"
      status={
        connected && (
          <Chip
            variant="caption"
            color={state?.problem ? "warning" : "success"}
          >
            {state?.problem ? "Failed" : "Connected"}
          </Chip>
        )
      }
      actions={
        <>
          {state !== null && !connected && (
            <Button
              disabled={busy !== null}
              onClick={() => setConnecting(true)}
            >
              Connect Treg
            </Button>
          )}
          <ConnectDialog
            open={connecting}
            tokenLast4={state?.token_last4 ?? null}
            onOpenChange={setConnecting}
            onSaved={(value) => {
              setState(value);
              setConnecting(false);
              setTab("overview");
            }}
          />
          <AlertDialog
            open={leaving}
            onOpenChange={(o) => busy === null && setLeaving(o)}
          >
            <AlertDialogContent>
              <AlertDialogHeader>
                <AlertDialogTitle>Disconnect Treg?</AlertDialogTitle>
                <AlertDialogDescription>
                  Find people, the X lookup and AI stop calling Treg for{" "}
                  {projectName}. The balance stays on the team in Treg, and the
                  calls already made stay listed here.
                </AlertDialogDescription>
              </AlertDialogHeader>
              <AlertDialogFooter>
                <AlertDialogCancel>Cancel</AlertDialogCancel>
                <AlertDialogAction onClick={() => void leave()}>
                  Disconnect
                </AlertDialogAction>
              </AlertDialogFooter>
            </AlertDialogContent>
          </AlertDialog>
        </>
      }
      tabs={TABS}
      tab={shown}
      onTab={setTab}
    >
      {(problem ?? state?.problem) && (
        <Alert variant="destructive">
          <AlertDescription>{problem ?? state?.problem}</AlertDescription>
        </Alert>
      )}

      {state === null ? (
        !problem && (
          <div
            aria-busy="true"
            aria-label="Loading"
            className="flex flex-col gap-2"
          >
            <Skeleton className="h-16 w-full rounded-[14px]" />
            <Skeleton className="h-16 w-full rounded-[14px]" />
          </div>
        )
      ) : !connected && shown !== "tools" ? (
        <Empty className="border border-dashed">
          <EmptyHeader>
            <EmptyTitle>Treg is not connected</EmptyTitle>
            <EmptyDescription>
              Connect {projectName}&apos;s own Treg team token. Every call then
              bills that team, under the caps you set here.
            </EmptyDescription>
          </EmptyHeader>
          <Button disabled={busy !== null} onClick={() => setConnecting(true)}>
            Connect Treg
          </Button>
        </Empty>
      ) : shown === "overview" ? (
        <Overview state={state} onCalls={() => setTab("calls")} />
      ) : shown === "calls" ? (
        <Calls />
      ) : shown === "tools" ? (
        <Tools state={state} onSaved={setState} />
      ) : (
        <SettingsTab
          projectName={projectName}
          state={state}
          onSaved={setState}
          busy={busy}
          act={act}
          onChangeToken={() => setConnecting(true)}
          onDisconnect={() => setLeaving(true)}
        />
      )}
    </PageFrame>
  );
}
