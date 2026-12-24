import {
  PageFrame,
  usePageTab,
  useProject,
  useToast,
  useConnections,
  useConnecting,
  useCanChange,
  useCanAnswer,
} from "@shipvoice/sdk-ui";
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
  Avatar,
  AvatarFallback,
  Button,
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@shipvoice/sdk-ui/kit";
import {
  AtSign,
  ChevronDown,
  Inbox as InboxIcon,
  LogIn,
  Megaphone,
  NotebookPen,
  SlidersHorizontal,
  Unplug,
} from "lucide-react";
import { useEffect, useState } from "react";

import type { XAccount } from "./host.js";
import { initials, useX } from "./parts.js";
import { Posts } from "./posts.js";
import { PeopleInbox } from "./inbox.js";
import { Marketing } from "./marketing.js";
import { Spending } from "./spending.js";

const TABS = [
  { id: "posts", label: "Posts", icon: Megaphone },
  { id: "inbox", label: "Inbox", icon: InboxIcon },
  { id: "marketing", label: "Marketing", icon: NotebookPen },
];

/**
 * One client's X account: its posts, the people who write to it and the brief
 * it posts from. The account's menu holds the monthly cap, the pause, signing
 * in again and disconnecting.
 */
export function X() {
  const { name: projectName } = useProject();
  const x = useX();
  const toast = useToast();
  const canChange = useCanChange();
  const canAnswer = useCanAnswer();
  const { reconnect, connectionChanged } = useConnecting();
  const [shown, setTab] = usePageTab(["posts", "inbox", "marketing"]);
  // The person a tagged post's Reply opens in the Inbox.
  const [person, setPerson] = useState<string | null>(null);
  // One account per project: the first is the one.
  const account = useConnections()[0] ?? null;
  const [settings, setSettings] = useState<XAccount | null>(null);
  const [aiOn, setAiOn] = useState<boolean | null>(null);
  const [reread, setReread] = useState(0);
  const [answering, setAnswering] = useState(false);
  const [leaving, setLeaving] = useState(false);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (!account) return;
    let live = true;
    x.account(account.id)
      .then((found) => {
        if (!live) return;
        setSettings(found.account);
        setAiOn(found.aiOn);
      })
      .catch(() => live && setSettings(null));
    return () => {
      live = false;
    };
  }, [account, reread]);

  const handle = settings?.username ?? account?.name.replace(/^@/, "") ?? null;

  async function disconnect(): Promise<void> {
    if (!account) return;
    setBusy(true);
    try {
      await x.disconnect(account.id);
      connectionChanged();
      toast.success("Disconnected. Nothing more goes out on this account.");
      setLeaving(false);
    } catch (e) {
      toast.error(
        "That was not saved",
        e instanceof Error ? e.message : "Try it again.",
      );
    } finally {
      setBusy(false);
    }
  }

  return (
    <PageFrame
      name="X"
      // The logo beside it already says X; the name stays for screen readers.
      nameHidden
      actions={
        account ? (
          <DropdownMenu>
            <DropdownMenuTrigger asChild>
              <Button variant="secondary" className="rounded-full pl-1.5">
                <Avatar className="size-6">
                  <AvatarFallback className="bg-foreground text-[10px] text-background">
                    {initials(handle ?? "X")}
                  </AvatarFallback>
                </Avatar>
                {handle ? `@${handle}` : account.name}
                <ChevronDown
                  data-icon="inline-end"
                  className="text-muted-foreground"
                />
              </Button>
            </DropdownMenuTrigger>
            <DropdownMenuContent align="end" className="w-64">
              <DropdownMenuLabel className="font-normal text-muted-foreground">
                One X account per project
              </DropdownMenuLabel>
              <DropdownMenuSeparator />
              <DropdownMenuItem
                disabled={!canChange}
                onSelect={() => setAnswering(true)}
              >
                <SlidersHorizontal />
                Monthly cap and pause
              </DropdownMenuItem>
              <DropdownMenuItem disabled={!canChange} onSelect={reconnect}>
                <LogIn />
                Sign in again
              </DropdownMenuItem>
              <DropdownMenuSeparator />
              <DropdownMenuItem
                variant="destructive"
                disabled={!canChange}
                onSelect={() => setLeaving(true)}
              >
                <Unplug />
                Disconnect account
              </DropdownMenuItem>
            </DropdownMenuContent>
          </DropdownMenu>
        ) : (
          canChange && <Button onClick={reconnect}>Connect X account</Button>
        )
      }
      tabs={account ? TABS : []}
      tab={shown}
      onTab={setTab}
      bodyClassName={account ? "block max-w-[1280px]" : "block max-w-[1100px]"}
    >
      {account ? (
        shown === "posts" ? (
          <Posts
            connectionId={account.id}
            handle={handle}
            canDecide={canAnswer}
            onReply={(contactId) => {
              setPerson(contactId);
              setTab("inbox");
            }}
          />
        ) : shown === "inbox" ? (
          <PeopleInbox
            connectionId={account.id}
            canAnswer={canAnswer}
            openFirst={person}
            // A refusal can mean the sign-in ended; the chip above says so.
            onNotSent={connectionChanged}
          />
        ) : settings ? (
          <Marketing
            key={settings.connection_id}
            account={settings}
            aiOn={aiOn}
            canChange={canChange}
            onSaved={setSettings}
          />
        ) : null
      ) : (
        <div className="flex flex-col items-start gap-3 rounded-[22px] bg-background p-5 text-[14px] ring-1 ring-black/[.06]">
          <span className="grid size-9 place-items-center rounded-full bg-muted">
            <AtSign
              aria-hidden="true"
              className="size-4 text-muted-foreground"
            />
          </span>
          <h3 className="text-[15px] font-semibold">
            Connect the X account for {projectName}
          </h3>
          <p className="max-w-prose text-muted-foreground">
            Sign in at X as the account ShipVoice AI posts and answers as. Use
            an account labelled as automated on X, not a person&apos;s own
            account. One X account per project; its posts and the people who
            write to it show here.
          </p>
          {canChange && <Button onClick={reconnect}>Connect X account</Button>}
        </div>
      )}

      <Dialog
        open={answering}
        onOpenChange={(o) => {
          setAnswering(o);
          if (!o) setReread((n) => n + 1);
        }}
      >
        <DialogContent className="gap-4 rounded-[22px] sm:max-w-[520px]">
          <DialogHeader>
            <DialogTitle>Monthly cap and pause</DialogTitle>
            <DialogDescription>
              What may be spent on {handle ? `@${handle}` : "this account"} each
              month. X replies to a post once, and sends a direct message only
              to someone who wrote first.
            </DialogDescription>
          </DialogHeader>
          {account && (
            <Spending connectionId={account.id} canChange={canChange} />
          )}
        </DialogContent>
      </Dialog>

      <AlertDialog open={leaving} onOpenChange={setLeaving}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>
              Disconnect {handle ? `@${handle}` : "this account"}?
            </AlertDialogTitle>
            <AlertDialogDescription>
              Nothing more goes out on it: no posts, replies or messages.
              Scheduled posts stay unsent. You can sign in again later.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel disabled={busy}>Keep it</AlertDialogCancel>
            <AlertDialogAction
              variant="destructive"
              disabled={busy}
              onClick={(e) => {
                e.preventDefault();
                void disconnect();
              }}
            >
              Disconnect account
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </PageFrame>
  );
}
