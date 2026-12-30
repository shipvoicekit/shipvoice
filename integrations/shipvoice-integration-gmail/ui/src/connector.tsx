/**
 * Gmail under Connectors: each person signs in to their own mailbox with one
 * click, and what is theirs to decide about it is in its menu. The Google app
 * and everyone's mailboxes are on the integration's page.
 */
import { Address } from "./address.js";
import { useHostActions, type ConnectorProps } from "@shipvoice/sdk-ui";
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
  DropdownMenu,
  DropdownMenuCheckboxItem,
  DropdownMenuContent,
  DropdownMenuGroup,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
  Item,
  ItemActions,
  ItemContent,
  ItemDescription,
  ItemGroup,
  ItemMedia,
  ItemTitle,
  Skeleton,
  Spinner,
} from "@shipvoice/sdk-ui/kit";
import { Ellipsis } from "lucide-react";
import { useEffect, useState } from "react";

import { useConnect } from "./connect.js";
import { Returned } from "./returned.js";
import type { Mailbox, Mailboxes } from "./read-only.js";

export function Connector({ logo }: ConnectorProps) {
  const boxes = useHostActions().teamMailboxes as Mailboxes | undefined;
  const { busy, problem, connect } = useConnect();
  const [mine, setMine] = useState<Mailbox[] | null>(null);
  const [failed, setFailed] = useState<string | null>(null);
  const [leaving, setLeaving] = useState<Mailbox | null>(null);

  useEffect(() => {
    let live = true;
    boxes
      ?.list()
      .then((list) => live && setMine(list.filter((b) => b.mine)))
      .catch(() => live && setFailed("Your mailboxes could not be read."));
    return () => {
      live = false;
    };
  }, [boxes]);
  if (!boxes) return null;

  async function change(
    work: Promise<unknown>,
    next: (list: Mailbox[]) => Mailbox[],
  ): Promise<void> {
    setFailed(null);
    try {
      await work;
      setMine((list) => next(list ?? []));
    } catch {
      setFailed("That could not be changed. Try again.");
    }
  }
  const set = (box: Mailbox, now: Partial<Mailbox>) => (list: Mailbox[]) =>
    list.map((b) => (b.id === box.id ? { ...b, ...now } : b));

  const connectButton = (label: string) => (
    <Button
      variant={label === "Connect" ? "default" : "outline"}
      size="sm"
      className={label === "Connect" ? undefined : "self-start"}
      disabled={busy}
      onClick={() => void connect()}
    >
      {busy && <Spinner data-icon="inline-start" />}
      {label}
    </Button>
  );
  const wrong = problem ?? failed;

  return (
    <div className="flex flex-col gap-3">
      <Returned />
      {wrong && (
        <Alert variant="destructive">
          <AlertDescription>{wrong}</AlertDescription>
        </Alert>
      )}
      {mine === null ? (
        !failed && <Skeleton className="h-16 w-full rounded-[14px]" />
      ) : mine.length === 0 ? (
        <Item variant="outline">
          <ItemMedia>{logo}</ItemMedia>
          <ItemContent>
            <ItemTitle>Gmail</ItemTitle>
            <ItemDescription>
              Your email with this client's contacts shows on their records.
            </ItemDescription>
          </ItemContent>
          <ItemActions>{connectButton("Connect")}</ItemActions>
        </Item>
      ) : (
        <>
          <ItemGroup aria-label="Your mailboxes" className="gap-2">
            {mine.map((box) => {
              const connected =
                box.status === "connected" && (box.can_send || box.read_only);
              return (
                <Item key={box.id} variant="outline" role="listitem">
                  <ItemMedia>{logo}</ItemMedia>
                  <ItemContent className="min-w-0">
                    <ItemTitle>
                      <Address of={box.address} />
                    </ItemTitle>
                    <ItemDescription>
                      {connected ? "Connected, " : "Not being read, "}
                      {box.read_only && "read only, "}
                      {box.private ? "private to you" : "shared with the team"}
                    </ItemDescription>
                  </ItemContent>
                  <ItemActions>
                    {!connected && (
                      <Button
                        size="sm"
                        variant="outline"
                        disabled={busy}
                        onClick={() => void connect()}
                      >
                        Sign in again
                      </Button>
                    )}
                    <DropdownMenu>
                      <DropdownMenuTrigger asChild>
                        <Button
                          variant="ghost"
                          size="icon-sm"
                          aria-label={`Options for ${box.address}`}
                        >
                          <Ellipsis />
                        </Button>
                      </DropdownMenuTrigger>
                      <DropdownMenuContent align="end" className="w-60">
                        <DropdownMenuGroup>
                          <DropdownMenuCheckboxItem
                            checked={box.private ?? false}
                            onCheckedChange={(on) =>
                              void change(
                                boxes.setPrivate(box.id, on),
                                set(box, { private: on }),
                              )
                            }
                          >
                            Keep my mail private
                          </DropdownMenuCheckboxItem>
                          <DropdownMenuCheckboxItem
                            checked={box.agents ?? false}
                            onCheckedChange={(on) =>
                              void change(
                                boxes.setAgentUse(box.id, on),
                                set(box, { agents: on }),
                              )
                            }
                          >
                            Agents may {box.read_only ? "read" : "use"} this
                            mailbox
                          </DropdownMenuCheckboxItem>
                          {boxes.setReadOnly && (
                            <DropdownMenuCheckboxItem
                              checked={box.read_only ?? false}
                              onCheckedChange={(on) =>
                                void change(
                                  boxes.setReadOnly!(box.id, on)
                                    .then(() => boxes.list())
                                    .then((list) =>
                                      setMine(list.filter((b) => b.mine)),
                                    ),
                                  (list) => list,
                                )
                              }
                            >
                              Read only, never send
                            </DropdownMenuCheckboxItem>
                          )}
                        </DropdownMenuGroup>
                        <DropdownMenuSeparator />
                        <DropdownMenuGroup>
                          <DropdownMenuItem
                            variant="destructive"
                            onSelect={() => setLeaving(box)}
                          >
                            Disconnect
                          </DropdownMenuItem>
                        </DropdownMenuGroup>
                      </DropdownMenuContent>
                    </DropdownMenu>
                  </ItemActions>
                </Item>
              );
            })}
          </ItemGroup>
          {connectButton("Connect another Gmail")}
        </>
      )}
      <AlertDialog
        open={leaving !== null}
        onOpenChange={(open) => !open && setLeaving(null)}
      >
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>Disconnect {leaving?.address}?</AlertDialogTitle>
            <AlertDialogDescription>
              It stops being read, and agents can no longer use it. Emails
              already filed on contacts stay. You can connect it again later.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Cancel</AlertDialogCancel>
            <AlertDialogAction
              variant="destructive"
              onClick={() => {
                const box = leaving;
                if (box)
                  void change(boxes.remove(box.id), (list) =>
                    list.filter((b) => b.id !== box.id),
                  );
              }}
            >
              Disconnect
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </div>
  );
}
