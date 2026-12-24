/**
 * Gmail's Settings: a card for each mailbox. Its owner says who sees its mail
 * and whether agents use it; a teammate's card only shows what they chose.
 * The mailboxes are the host's, through its teamMailboxes action.
 */
import { useHostActions, useWhen, type TeamMailbox } from "@shipvoice/sdk-ui";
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
  FieldContent,
  FieldDescription,
  FieldGroup,
  FieldLabel,
  FieldSeparator,
  Skeleton,
  Spinner,
  Switch,
} from "@shipvoice/sdk-ui/kit";
import { useEffect, useState, type ReactNode } from "react";

export type Mailbox = TeamMailbox;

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
        <Button
          variant="outline"
          size="sm"
          className="self-start"
          disabled={disabled}
        >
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

export function NoMailbox() {
  return (
    <Empty className="border border-dashed">
      <EmptyHeader>
        <EmptyTitle>No mailbox is connected yet</EmptyTitle>
        <EmptyDescription>
          Each person connects their own and sends from it. Mail with this
          client&apos;s contacts shows on their records within five minutes.
        </EmptyDescription>
      </EmptyHeader>
    </Empty>
  );
}

/** What a card says of its mailbox, one line each. */
function Facts({ rows }: { rows: [string, string][] }) {
  return (
    <dl className="grid grid-cols-[auto_1fr] gap-x-6 gap-y-3 text-[14px]">
      {rows.map(([name, value]) => (
        <div key={name} className="contents">
          <dt className="text-muted-foreground">{name}</dt>
          <dd>{value}</dd>
        </div>
      ))}
    </dl>
  );
}

/** Every mailbox of the client, or with 'mine' only the reader's own. */
export function SettingsPanel({
  mine = false,
  empty = <NoMailbox />,
  children,
}: {
  mine?: boolean;
  /** Shown when there is none. */
  empty?: ReactNode;
  /** Drawn under the cards, when there are some. */
  children?: ReactNode;
}) {
  const boxes = useHostActions().teamMailboxes!;
  const when = useWhen();
  const [mailboxes, setMailboxes] = useState<Mailbox[] | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [problem, setProblem] = useState<string | null>(null);

  useEffect(() => {
    let live = true;
    boxes
      .list()
      .then(
        (list) =>
          live && setMailboxes(mine ? list.filter((b) => b.mine) : list),
      )
      .catch(() => live && setProblem("The mailboxes could not be read."));
    return () => {
      live = false;
    };
  }, [boxes, mine]);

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

  const disconnect = (box: Mailbox) =>
    change(
      box.id,
      () => boxes.remove(box.id),
      (list) => list.filter((b) => b.id !== box.id),
      "The mailbox could not be disconnected.",
    );
  const hide = (box: Mailbox, on: boolean) =>
    change(
      `private-${box.id}`,
      () => boxes.setPrivate(box.id, on),
      (list) => list.map((b) => (b.id === box.id ? { ...b, private: on } : b)),
      "The mailbox could not be changed.",
    );
  const lend = (box: Mailbox, on: boolean) =>
    change(
      `agents-${box.id}`,
      () => boxes.setAgentUse(box.id, on),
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
        empty
      ) : (
        <ul
          aria-label="Mailboxes"
          className={
            mine ? "grid gap-4" : "grid gap-4 lg:grid-cols-2 lg:items-start"
          }
        >
          {mailboxes.map((box) => {
            const connected = box.status === "connected";
            const read = box.last_read_at ? when(box.last_read_at) : "Not yet";
            return (
              <li
                key={box.id}
                className="flex flex-col gap-5 rounded-[22px] bg-background p-5 ring-1 ring-black/[.06]"
              >
                <div className="flex flex-wrap items-center gap-2">
                  <h3 className="min-w-0 text-[15px] font-semibold break-all">
                    {box.address}
                  </h3>
                  <Badge variant={connected ? "success" : "warning"}>
                    {connected ? "Connected" : "Sign in again"}
                  </Badge>
                </div>
                {box.problem && (
                  <Alert variant="destructive">
                    <AlertDescription>{box.problem}</AlertDescription>
                  </Alert>
                )}
                {box.mine ? (
                  <>
                    <Facts
                      rows={[
                        ...(mine ? [] : [["Owner", "You"] as [string, string]]),
                        ["Last read", read],
                        ...(connected && !box.can_send
                          ? [
                              [
                                "Sending",
                                "Off. Connect it again to send from it.",
                              ] as [string, string],
                            ]
                          : []),
                      ]}
                    />
                    <FieldGroup>
                      <FieldSeparator />
                      <Field orientation="horizontal">
                        <FieldContent>
                          <FieldLabel htmlFor={`private-${box.id}`}>
                            Keep my mail private
                          </FieldLabel>
                          <FieldDescription>
                            New emails from this mailbox show only to you.
                          </FieldDescription>
                        </FieldContent>
                        <Switch
                          id={`private-${box.id}`}
                          checked={box.private ?? false}
                          disabled={busy !== null}
                          onCheckedChange={(on) => void hide(box, on)}
                        />
                      </Field>
                      <FieldSeparator />
                      <Field orientation="horizontal">
                        <FieldContent>
                          <FieldLabel htmlFor={`agents-${box.id}`}>
                            Agents may use this mailbox
                          </FieldLabel>
                          <FieldDescription>
                            They can search, read, draft and send from it.
                          </FieldDescription>
                        </FieldContent>
                        <Switch
                          id={`agents-${box.id}`}
                          checked={box.agents ?? false}
                          disabled={busy !== null}
                          onCheckedChange={(on) => void lend(box, on)}
                        />
                      </Field>
                    </FieldGroup>
                  </>
                ) : (
                  <Facts
                    rows={[
                      ["Owner", box.owner_name ?? "A teammate"],
                      ["Last read", read],
                      [
                        "Mail",
                        box.private ? "Private" : "Shared with the team",
                      ],
                      ["Agents", box.agents ? "May use it" : "Not allowed"],
                    ]}
                  />
                )}
                {(box.mine || box.can_remove) && (
                  <Disconnect
                    title={
                      box.mine
                        ? `Disconnect ${box.address}?`
                        : `Disconnect ${box.owner_name ?? "a teammate"}'s mailbox?`
                    }
                    description={
                      box.mine
                        ? "It stops being read, and agents can no longer use it. Emails already filed on contacts stay. You can connect it again later."
                        : `${box.address} stops being read, and agents can no longer use it. Its emails leave ShipVoice; Gmail keeps them, and the contacts stay. Only its owner can connect it again.`
                    }
                    busy={busy === box.id}
                    disabled={busy !== null}
                    onConfirm={() => void disconnect(box)}
                  />
                )}
              </li>
            );
          })}
        </ul>
      )}
      {mailboxes !== null && mailboxes.length > 0 && children}
    </div>
  );
}
