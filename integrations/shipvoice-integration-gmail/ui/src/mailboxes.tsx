/**
 * Gmail's Mailboxes tab: each person's own mailboxes on this client. The
 * mailboxes, their mail and the Email tab are ShipVoice Pro's; this page only
 * shows them, through Pro's own routes ('/projects/<project>/gmail').
 */
import { useConsoleApi, useProject } from "@shipvoice/sdk-ui";
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
  AlertDialogTrigger,
  Alert,
  AlertDescription,
  Badge,
  Button,
  Empty,
  EmptyDescription,
  EmptyHeader,
  EmptyTitle,
  Field,
  FieldLabel,
  Item,
  ItemActions,
  ItemContent,
  ItemDescription,
  ItemGroup,
  ItemTitle,
  Skeleton,
  Spinner,
  Switch,
} from "@shipvoice/sdk-ui/kit";
import { useEffect, useState } from "react";

export type Mailbox = {
  id: string;
  address: string;
  owner_id: string | null;
  /** True when it is the signed-in person's own. */
  mine: boolean;
  owner_name?: string | null;
  /** The signed-in person may disconnect it: its owner, or an agency owner. */
  can_remove?: boolean;
  status: string;
  problem: string | null;
  last_read_at: string | null;
  /** Google let it send; a read-only sign-in signs in again to send. */
  can_send?: boolean;
  /** Its owner lets agents use it on calls. */
  agents?: boolean;
  /** Its owner keeps its mail to themselves; the team does not see it. */
  private?: boolean;
};

export function ago(at: string, now = Date.now()): string {
  const seconds = Math.round((new Date(at).getTime() - now) / 1000);
  const fmt = new Intl.RelativeTimeFormat(undefined, { numeric: "auto" });
  const units: [Intl.RelativeTimeFormatUnit, number][] = [
    ["day", 86_400],
    ["hour", 3_600],
    ["minute", 60],
  ];
  for (const [unit, size] of units) {
    if (Math.abs(seconds) >= size)
      return fmt.format(Math.round(seconds / size), unit);
  }
  return fmt.format(0, "minute");
}

function lastRead(box: Mailbox): string {
  if (box.status !== "connected") return box.problem ?? "Sign in again";
  // A connected mailbox whose last read was refused says why.
  if (box.problem) return box.problem;
  return box.last_read_at ? `Read ${ago(box.last_read_at)}` : "Not read yet";
}

function Disconnect({
  title,
  description,
  busy,
  disabled,
  onConfirm,
}: {
  title: string;
  description: string;
  busy: boolean;
  disabled: boolean;
  onConfirm: () => void;
}) {
  return (
    <AlertDialog>
      <AlertDialogTrigger asChild>
        <Button variant="outline" size="sm" disabled={disabled}>
          {busy && <Spinner data-icon="inline-start" />}
          Disconnect
        </Button>
      </AlertDialogTrigger>
      <AlertDialogContent>
        <AlertDialogHeader>
          <AlertDialogTitle>{title}</AlertDialogTitle>
          <AlertDialogDescription>{description}</AlertDialogDescription>
        </AlertDialogHeader>
        <AlertDialogFooter>
          <AlertDialogCancel>Cancel</AlertDialogCancel>
          <AlertDialogAction variant="destructive" onClick={onConfirm}>
            Disconnect
          </AlertDialogAction>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  );
}

export function MailboxesPanel() {
  const api = useConsoleApi();
  const project = useProject();
  const root = `/projects/${encodeURIComponent(project.id)}/gmail`;
  const [mailboxes, setMailboxes] = useState<Mailbox[] | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [problem, setProblem] = useState<string | null>(null);

  useEffect(() => {
    let live = true;
    api
      .get<Mailbox[]>(root)
      .then((list) => live && setMailboxes(list))
      .catch(() => live && setProblem("The mailboxes could not be read."));
    return () => {
      live = false;
    };
  }, [api, root]);

  async function change(
    key: string,
    work: () => Promise<unknown>,
    next: (list: Mailbox[]) => Mailbox[],
    failed: string,
  ): Promise<void> {
    setBusy(key);
    setProblem(null);
    try {
      await work();
      setMailboxes((list) => next(list ?? []));
    } catch (e) {
      setProblem(e instanceof Error ? e.message : failed);
    } finally {
      setBusy(null);
    }
  }

  const path = (box: Mailbox) => `${root}/${encodeURIComponent(box.id)}`;
  const disconnect = (box: Mailbox) =>
    change(
      box.id,
      () => api.delete(path(box)),
      (list) => list.filter((b) => b.id !== box.id),
      "The mailbox could not be disconnected.",
    );
  const hide = (box: Mailbox, on: boolean) =>
    change(
      `private-${box.id}`,
      () => api.put(`${path(box)}/private`, { on }),
      (list) => list.map((b) => (b.id === box.id ? { ...b, private: on } : b)),
      "The mailbox could not be changed.",
    );
  const lend = (box: Mailbox, on: boolean) =>
    change(
      `agents-${box.id}`,
      () => api.put(`${path(box)}/agent-use`, { on }),
      (list) => list.map((b) => (b.id === box.id ? { ...b, agents: on } : b)),
      "The mailbox could not be changed.",
    );

  return (
    <div className="flex flex-col gap-4">
      {problem && (
        <Alert variant="destructive">
          <AlertDescription>{problem}</AlertDescription>
        </Alert>
      )}
      {mailboxes === null ? (
        !problem && (
          <div
            aria-busy="true"
            aria-label="Loading mailboxes"
            className="flex flex-col gap-2"
          >
            <Skeleton className="h-16 w-full rounded-[14px]" />
            <Skeleton className="h-16 w-full rounded-[14px]" />
          </div>
        )
      ) : mailboxes.length === 0 ? (
        <Empty className="border border-dashed">
          <EmptyHeader>
            <EmptyTitle>No mailbox is connected yet</EmptyTitle>
            <EmptyDescription>
              Each person connects their own and sends from it. Mail with this
              client&apos;s contacts shows on their records within five minutes.
            </EmptyDescription>
          </EmptyHeader>
        </Empty>
      ) : (
        <ItemGroup aria-label="Mailboxes" className="gap-2">
          {mailboxes.map((box) => (
            <Item key={box.id} role="listitem" variant="outline">
              <ItemContent>
                <ItemTitle>
                  {box.address}
                  {box.mine && <Badge variant="secondary">You</Badge>}
                  {box.mine && box.status === "connected" && !box.can_send && (
                    <Badge variant="outline">Read only</Badge>
                  )}
                </ItemTitle>
                <ItemDescription>
                  {!box.mine && `${box.owner_name ?? "A teammate"}. `}
                  {lastRead(box)}
                  {box.mine &&
                    box.status === "connected" &&
                    !box.can_send &&
                    ". Connect it again to send from it."}
                </ItemDescription>
              </ItemContent>
              {!box.mine && box.private && (
                <Badge variant="outline">Private</Badge>
              )}
              {!box.mine && box.agents && (
                <Badge variant="outline">Agents may use it</Badge>
              )}
              {!box.mine && box.can_remove && (
                <ItemActions>
                  <Disconnect
                    title={`Disconnect ${box.owner_name ?? "a teammate"}'s mailbox?`}
                    description={`${box.address} stops being read, and agents can no longer use it. Its emails leave ShipVoice; Gmail keeps them, and the contacts stay. Only its owner can connect it again.`}
                    busy={busy === box.id}
                    disabled={busy !== null}
                    onConfirm={() => void disconnect(box)}
                  />
                </ItemActions>
              )}
              {box.mine && (
                <ItemActions className="flex-wrap gap-4">
                  <Field orientation="horizontal" className="w-auto">
                    <Switch
                      id={`private-${box.id}`}
                      checked={box.private ?? false}
                      disabled={busy !== null}
                      onCheckedChange={(on) => void hide(box, on)}
                    />
                    <FieldLabel
                      htmlFor={`private-${box.id}`}
                      className="font-normal"
                    >
                      Keep my mail private
                    </FieldLabel>
                  </Field>
                  <Field orientation="horizontal" className="w-auto">
                    <Switch
                      id={`agents-${box.id}`}
                      checked={box.agents ?? false}
                      disabled={busy !== null}
                      onCheckedChange={(on) => void lend(box, on)}
                    />
                    <FieldLabel
                      htmlFor={`agents-${box.id}`}
                      className="font-normal"
                    >
                      Agents may use this mailbox
                    </FieldLabel>
                  </Field>
                  <Disconnect
                    title={`Disconnect ${box.address}?`}
                    description="It stops being read, and agents can no longer use it. Emails already filed on contacts stay. You can connect it again later."
                    busy={busy === box.id}
                    disabled={busy !== null}
                    onConfirm={() => void disconnect(box)}
                  />
                </ItemActions>
              )}
            </Item>
          ))}
        </ItemGroup>
      )}
    </div>
  );
}
