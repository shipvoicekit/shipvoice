/**
 * Gmail's whole page: Overview, the mail of each day; Tools, what an agent
 * can do through a mailbox its owner lets agents use; and Settings, each
 * mailbox and what its owner allows. Each person signs in to their own.
 */
import {
  PageFrame,
  SignInApp,
  ToolList,
  usePageTab,
  useHostActions,
  type ProvidedTool,
} from "@shipvoice/sdk-ui";
import {
  Alert,
  AlertDescription,
  Button,
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  Empty,
  EmptyDescription,
  EmptyHeader,
  EmptyTitle,
  Skeleton,
  Spinner,
} from "@shipvoice/sdk-ui/kit";
import { LayoutDashboard, Settings2, Wrench } from "lucide-react";
import { useEffect, useState } from "react";

import { OverviewPanel } from "./overview.js";
import { SettingsPanel } from "./settings.js";

/** A signed-out person is told by the host itself, so the page says nothing. */
const signedOut = (e: unknown): boolean =>
  e instanceof Error && "status" in e && e.status === 401;

export function Gmail() {
  const api = useHostActions().teamMailboxes;
  const signIn = api?.returned;
  // Back from Google's sign-in, the new mailbox is what the person looks for.
  const [tab, setTab] = usePageTab(
    signIn
      ? ["settings", "overview", "tools"]
      : ["overview", "tools", "settings"],
  );
  const [offered, setOffered] = useState<ProvidedTool[] | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  // Whether the Google app is set up; null while unknown.
  const [appReady, setAppReady] = useState<boolean | null>(null);
  const [connecting, setConnecting] = useState(false);

  useEffect(() => {
    let live = true;
    (api?.tools?.() ?? Promise.resolve([]))
      .then((list) => live && setOffered(list))
      .catch((e: unknown) => {
        if (live && !signedOut(e)) setProblem("The tools could not be read.");
      });
    return () => {
      live = false;
    };
  }, [api]);

  async function connect(): Promise<void> {
    if (!api?.connect) return;
    setBusy("connect");
    setProblem(null);
    try {
      window.location.assign(await api.connect());
    } catch (e) {
      setProblem(
        e instanceof Error ? e.message : "Google sign-in could not start.",
      );
      setBusy(null);
    }
  }

  return (
    <PageFrame
      name="Gmail"
      actions={
        <>
          <Button disabled={busy !== null} onClick={() => setConnecting(true)}>
            Connect a Gmail
          </Button>
          <Dialog
            open={connecting}
            onOpenChange={(open) => {
              if (busy === null) setConnecting(open);
            }}
          >
            <DialogContent className="sm:max-w-lg">
              <DialogHeader>
                <DialogTitle>Connect a Gmail</DialogTitle>
                <DialogDescription>
                  Sign in with your own Google account. Your conversations land
                  on this client's contacts for the team to see, unless you keep
                  your mail private. Only you send from it or let agents use it.
                </DialogDescription>
              </DialogHeader>
              <SignInApp app="google" onReady={setAppReady} quietWhenReady />
              {problem && connecting && (
                <Alert variant="destructive">
                  <AlertDescription>{problem}</AlertDescription>
                </Alert>
              )}
              <DialogFooter>
                <Button
                  disabled={busy !== null || appReady === false}
                  onClick={() => void connect()}
                >
                  {busy === "connect" && <Spinner data-icon="inline-start" />}
                  Sign in with Google
                </Button>
              </DialogFooter>
            </DialogContent>
          </Dialog>
        </>
      }
      tabs={[
        { id: "overview", label: "Overview", icon: LayoutDashboard },
        {
          id: "tools",
          label: "Tools",
          icon: Wrench,
          count: offered?.length ?? null,
        },
        { id: "settings", label: "Settings", icon: Settings2 },
      ]}
      tab={tab}
      onTab={(id) => setTab(id)}
    >
      {signIn?.result === "done" && (
        <Alert>
          <AlertDescription>
            The mailbox is connected. The first read takes the last 30 days.
          </AlertDescription>
        </Alert>
      )}
      {signIn && signIn.result !== "done" && (
        <Alert variant="destructive">
          <AlertDescription>
            {signIn.result === "declined"
              ? "Google sign-in was cancelled. Nothing was connected."
              : (signIn.why ?? "Google did not accept the sign-in. Try again.")}
          </AlertDescription>
        </Alert>
      )}
      {problem && !connecting && tab === "tools" && (
        <Alert variant="destructive">
          <AlertDescription>{problem}</AlertDescription>
        </Alert>
      )}

      {!api ? (
        <Empty className="border border-dashed">
          <EmptyHeader>
            <EmptyTitle>Mailboxes live in ShipVoice</EmptyTitle>
            <EmptyDescription>
              Each person connects their own Gmail in ShipVoice Pro, and their
              mailboxes show here.
            </EmptyDescription>
          </EmptyHeader>
        </Empty>
      ) : tab === "overview" ? (
        <OverviewPanel />
      ) : tab === "settings" ? (
        <SettingsPanel />
      ) : offered === null ? (
        !problem && (
          <div
            aria-busy="true"
            aria-label="Loading tools"
            className="flex flex-col gap-2"
          >
            <Skeleton className="h-10 w-full rounded-[10px]" />
            <Skeleton className="h-10 w-full rounded-[10px]" />
          </div>
        )
      ) : (
        <ToolList tools={offered} />
      )}
    </PageFrame>
  );
}
