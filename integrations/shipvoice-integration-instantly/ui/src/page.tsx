/**
 * Instantly's whole page: Tools, what an agent can do with the workspace; and
 * Mailboxes, who each sends as, its warm-up and today's sending. The host keeps the API key; the page connects, reads and
 * disconnects through its 'instantly' action.
 */
import {
  ago,
  PageFrame,
  ToolList,
  usePageTab,
  useHostActions,
  useToast,
  type ProvidedTool,
} from "@shipvoice/sdk-ui";
import {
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
  Chip,
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuGroup,
  DropdownMenuItem,
  DropdownMenuTrigger,
  Empty,
  EmptyDescription,
  EmptyHeader,
  EmptyTitle,
  Skeleton,
  Spinner,
} from "@shipvoice/sdk-ui/kit";
import { Inbox, MoreHorizontal, RefreshCw, Wrench } from "lucide-react";
import { useEffect, useState } from "react";

import { ConnectDialog } from "./connect.js";
import type { InstantlyAccount } from "./host.js";
import { MailboxesPanel } from "./panels.js";

/** A signed-out person is told by the host itself, so the page says nothing. */
const signedOut = (e: unknown): boolean =>
  e instanceof Error && "status" in e && e.status === 401;

export function Instantly() {
  const api = useHostActions().instantly;
  const toast = useToast();
  const [tab, setTab] = usePageTab(["tools", "mailboxes"]);
  const [current, setCurrent] = useState<InstantlyAccount | null>(null);
  const [offered, setOffered] = useState<ProvidedTool[] | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [connecting, setConnecting] = useState(false);
  const [leaving, setLeaving] = useState(false);
  const connected = current?.connected ?? false;

  useEffect(() => {
    let live = true;
    api
      ?.read()
      .then((value) => live && setCurrent(value))
      .catch((e: unknown) => {
        if (live && !signedOut(e)) setProblem("Instantly could not be read.");
      });
    return () => {
      live = false;
    };
  }, [api]);

  useEffect(() => {
    if (tab !== "tools") return;
    let live = true;
    api
      ?.tools()
      .then((list) => live && setOffered(list))
      .catch((e: unknown) => {
        if (live && !signedOut(e)) setProblem("The tools could not be read.");
      });
    return () => {
      live = false;
    };
  }, [api, tab]);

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

  const sync = (): Promise<void> =>
    act(
      "sync",
      async () => {
        if (!api) return;
        setCurrent(await api.sync());
        toast.success("Instantly was read.");
      },
      "Instantly could not be read.",
    );

  const leave = (): Promise<void> =>
    act(
      "leave",
      async () => {
        if (!api) return;
        await api.disconnect();
        setCurrent({
          connected: false,
          problem: null,
          last_sync_at: null,
          key_last4: null,
          mailboxes: [],
        });
        setLeaving(false);
      },
      "Instantly could not be disconnected.",
    );

  return (
    <PageFrame
      name="Instantly"
      status={
        connected && (
          <Chip
            variant="caption"
            color={current?.problem ? "warning" : "success"}
          >
            {current?.problem ? "Failed" : "Connected"}
          </Chip>
        )
      }
      actions={
        <>
          {current === null ? null : connected ? (
            <div className="flex items-center gap-2">
              <span className="hidden text-[13px] text-muted-foreground sm:inline">
                {current?.last_sync_at
                  ? `Read ${ago(current.last_sync_at)}`
                  : "Not read yet"}
              </span>
              <Button
                variant="outline"
                disabled={busy !== null}
                onClick={() => void sync()}
              >
                {busy === "sync" ? (
                  <Spinner data-icon="inline-start" />
                ) : (
                  <RefreshCw data-icon="inline-start" />
                )}
                Sync now
              </Button>
              <DropdownMenu>
                <DropdownMenuTrigger asChild>
                  <Button
                    variant="ghost"
                    size="icon"
                    aria-label="Instantly account"
                  >
                    <MoreHorizontal />
                  </Button>
                </DropdownMenuTrigger>
                <DropdownMenuContent align="end">
                  <DropdownMenuGroup>
                    <DropdownMenuItem onSelect={() => setConnecting(true)}>
                      Change the API key
                    </DropdownMenuItem>
                    <DropdownMenuItem
                      variant="destructive"
                      onSelect={() => setLeaving(true)}
                    >
                      Disconnect
                    </DropdownMenuItem>
                  </DropdownMenuGroup>
                </DropdownMenuContent>
              </DropdownMenu>
            </div>
          ) : (
            <Button
              disabled={busy !== null}
              onClick={() => setConnecting(true)}
            >
              Connect Instantly
            </Button>
          )}
          <ConnectDialog
            open={connecting}
            keyLast4={current?.key_last4 ?? null}
            onOpenChange={setConnecting}
            onSaved={(value) => {
              setCurrent(value);
              setConnecting(false);
              setTab("mailboxes");
            }}
          />
          <AlertDialog
            open={leaving}
            onOpenChange={(o) => busy === null && setLeaving(o)}
          >
            <AlertDialogContent>
              <AlertDialogHeader>
                <AlertDialogTitle>Disconnect Instantly?</AlertDialogTitle>
                <AlertDialogDescription>
                  Instantly stops being read, and agents can no longer use it.
                  Campaigns keep running in Instantly. Emails already filed on
                  contacts stay.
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
      tabs={[
        { id: "tools", label: "Tools", icon: Wrench },
        {
          id: "mailboxes",
          label: "Mailboxes",
          icon: Inbox,
          count: connected ? (current?.mailboxes.length ?? null) : null,
        },
      ]}
      tab={tab}
      onTab={(id) => setTab(id)}
    >
      {(problem ?? current?.problem) && (
        <Alert variant="destructive">
          <AlertDescription>{problem ?? current?.problem}</AlertDescription>
        </Alert>
      )}

      {tab === "tools" ? (
        offered === null ? (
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
        )
      ) : current === null ? (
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
      ) : !connected ? (
        <Empty className="border border-dashed">
          <EmptyHeader>
            <EmptyTitle>Instantly is not connected</EmptyTitle>
            <EmptyDescription>
              Connect it with an API key. Its mailboxes show here, and replies
              land in the Inbox within two minutes.
            </EmptyDescription>
          </EmptyHeader>
          <Button disabled={busy !== null} onClick={() => setConnecting(true)}>
            Connect Instantly
          </Button>
        </Empty>
      ) : (
        <MailboxesPanel />
      )}
    </PageFrame>
  );
}
