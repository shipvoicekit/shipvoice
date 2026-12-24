/**
 * Gmail under Connectors: each person signs in to their own mailbox with one
 * click, and has one. What is theirs to decide about it opens under
 * Configure. The Google app and everyone's mailboxes are on the
 * integration's page.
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
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  Field,
  FieldContent,
  FieldDescription,
  FieldGroup,
  FieldLabel,
  Item,
  ItemActions,
  ItemContent,
  ItemDescription,
  ItemGroup,
  ItemMedia,
  ItemTitle,
  Skeleton,
  Spinner,
  Switch,
} from "@shipvoice/sdk-ui/kit";
import { useEffect, useState } from "react";

import { useConnect } from "./connect.js";
import { Returned } from "./returned.js";
import type { Mailbox } from "./settings.js";

const said = (box: Mailbox): string =>
  `${box.status === "connected" && box.can_send ? "Connected" : "Not being read"}, ${
    box.private ? "private to you" : "shared with the team"
  }`;

export function Connector({ logo }: ConnectorProps) {
  const boxes = useHostActions().teamMailboxes;
  const { busy, problem, connect } = useConnect();
  const [mine, setMine] = useState<Mailbox[] | null>(null);
  const [failed, setFailed] = useState<string | null>(null);
  const [leaving, setLeaving] = useState<Mailbox | null>(null);
  // The mailbox whose pop-up is open, by id, so a change shows in it at once.
  const [open, setOpen] = useState<string | null>(null);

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

  const wrong = problem ?? failed;
  const shown = mine?.find((b) => b.id === open);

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
          <ItemActions>
            <Button size="sm" disabled={busy} onClick={() => void connect()}>
              {busy && <Spinner data-icon="inline-start" />}
              Connect
            </Button>
          </ItemActions>
        </Item>
      ) : (
        <ItemGroup aria-label="Your mailbox" className="gap-2">
          {mine.map((box) => (
            <Item key={box.id} variant="outline" role="listitem">
              <ItemMedia>{logo}</ItemMedia>
              <ItemContent className="min-w-0">
                <ItemTitle>
                  <Address of={box.address} />
                </ItemTitle>
                <ItemDescription>{said(box)}</ItemDescription>
              </ItemContent>
              <ItemActions>
                <Button
                  size="sm"
                  variant="outline"
                  aria-label={`Configure ${box.address}`}
                  onClick={() => setOpen(box.id)}
                >
                  Configure
                </Button>
              </ItemActions>
            </Item>
          ))}
        </ItemGroup>
      )}
      <Dialog
        open={shown !== undefined}
        onOpenChange={(o) => !o && setOpen(null)}
      >
        {shown && (
          <DialogContent className="sm:max-w-md">
            <DialogHeader>
              <DialogTitle>
                <Address of={shown.address} />
              </DialogTitle>
              <DialogDescription>{said(shown)}</DialogDescription>
            </DialogHeader>
            <FieldGroup>
              <Field orientation="horizontal">
                <FieldContent>
                  <FieldLabel htmlFor="gmail-private">
                    Keep my mail private
                  </FieldLabel>
                  <FieldDescription>Only you see its emails.</FieldDescription>
                </FieldContent>
                <Switch
                  id="gmail-private"
                  checked={shown.private ?? false}
                  onCheckedChange={(on) =>
                    void change(
                      boxes.setPrivate(shown.id, on),
                      set(shown, { private: on }),
                    )
                  }
                />
              </Field>
              <Field orientation="horizontal">
                <FieldContent>
                  <FieldLabel htmlFor="gmail-agents">
                    Agents may use this mailbox
                  </FieldLabel>
                  <FieldDescription>
                    An agent can send email from it.
                  </FieldDescription>
                </FieldContent>
                <Switch
                  id="gmail-agents"
                  checked={shown.agents ?? false}
                  onCheckedChange={(on) =>
                    void change(
                      boxes.setAgentUse(shown.id, on),
                      set(shown, { agents: on }),
                    )
                  }
                />
              </Field>
            </FieldGroup>
            <DialogFooter className="sm:justify-between">
              <Button variant="ghost" onClick={() => setLeaving(shown)}>
                Disconnect
              </Button>
              {!(shown.status === "connected" && shown.can_send) && (
                <Button disabled={busy} onClick={() => void connect()}>
                  {busy && <Spinner data-icon="inline-start" />}
                  Sign in again
                </Button>
              )}
            </DialogFooter>
          </DialogContent>
        )}
      </Dialog>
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
                setOpen(null);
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
