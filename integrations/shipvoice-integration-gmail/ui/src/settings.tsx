/**
 * Gmail's mailboxes, a row for each person's: whose it is, whether it is being
 * read, and what they chose. Each person connects theirs under Connectors in
 * Settings. An agency owner may disconnect any of them, make it read only, or
 * shut agents out of it; only its owner lets them in.
 */
import { Address } from "./address.js";
import type { Mailbox, Mailboxes } from "./read-only.js";
import { useHostActions, useWhen } from "@shipvoice/sdk-ui";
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
  Skeleton,
  Spinner,
  Switch,
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@shipvoice/sdk-ui/kit";
import { Unplug } from "lucide-react";
import { useEffect, useState } from "react";

export type { Mailbox } from "./read-only.js";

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
          {busy ? (
            <Spinner data-icon="inline-start" />
          ) : (
            <Unplug className="sm:hidden" />
          )}
          <span className="max-sm:sr-only">Disconnect</span>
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
          Each person connects their own in Settings, Connectors.
        </EmptyDescription>
      </EmptyHeader>
    </Empty>
  );
}

const PANEL = "rounded-[22px] bg-background p-5 ring-1 ring-black/[.06]";

export function SettingsPanel() {
  const boxes = useHostActions().teamMailboxes! as Mailboxes;
  const when = useWhen();
  const [mailboxes, setMailboxes] = useState<Mailbox[] | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [problem, setProblem] = useState<string | null>(null);

  useEffect(() => {
    let live = true;
    boxes
      .list()
      .then((list) => live && setMailboxes(list))
      .catch(() => live && setProblem("The mailboxes could not be read."));
    return () => {
      live = false;
    };
  }, [boxes]);

  async function disconnect(box: Mailbox): Promise<void> {
    setBusy(box.id);
    setProblem(null);
    try {
      await boxes.remove(box.id);
      setMailboxes((list) => (list ?? []).filter((b) => b.id !== box.id));
    } catch {
      setProblem("The mailbox could not be disconnected.");
    } finally {
      setBusy(null);
    }
  }

  async function change(
    box: Mailbox,
    work: Promise<void>,
    now: Partial<Mailbox>,
  ): Promise<void> {
    setBusy(box.id);
    setProblem(null);
    try {
      await work;
      setMailboxes((list) =>
        (list ?? []).map((b) => (b.id === box.id ? { ...b, ...now } : b)),
      );
    } catch {
      setProblem("The mailbox could not be changed. Try again.");
    } finally {
      setBusy(null);
    }
  }

  return (
    <>
      {problem && (
        <Alert variant="destructive">
          <AlertDescription>{problem}</AlertDescription>
        </Alert>
      )}
      {mailboxes === null ? (
        !problem && (
          <Skeleton
            aria-busy="true"
            aria-label="Loading mailboxes"
            className="h-40 w-full rounded-[22px]"
          />
        )
      ) : mailboxes.length === 0 ? (
        <NoMailbox />
      ) : (
        <section className={`${PANEL} flex flex-col gap-4`}>
          <h3 className="text-[15px] font-semibold">Mailboxes</h3>
          <Table aria-label="Mailboxes">
            <TableHeader>
              <TableRow>
                <TableHead>Mailbox</TableHead>
                <TableHead className="max-sm:hidden">Status</TableHead>
                <TableHead className="max-md:hidden">Mail</TableHead>
                <TableHead>Agents</TableHead>
                {boxes.setReadOnly && <TableHead>Read only</TableHead>}
                <TableHead className="max-lg:hidden">Last read</TableHead>
                <TableHead>
                  <span className="sr-only">Actions</span>
                </TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {mailboxes.map((box) => {
                const connected = box.status === "connected";
                return (
                  <TableRow key={box.id}>
                    <TableCell className="whitespace-normal">
                      <span className="font-medium">
                        <Address of={box.address} />
                      </span>
                      <span className="block text-[13px] text-muted-foreground">
                        {box.mine ? "You" : (box.owner_name ?? "A teammate")}
                      </span>
                      <span className="block text-[13px] text-muted-foreground sm:hidden">
                        {connected ? "Connected" : "Signed out"}
                      </span>
                      {box.problem && (
                        <span className="block text-[13px] text-destructive">
                          {box.problem}
                        </span>
                      )}
                    </TableCell>
                    <TableCell className="max-sm:hidden">
                      <Badge variant={connected ? "success" : "warning"}>
                        {connected ? "Connected" : "Signed out"}
                      </Badge>
                    </TableCell>
                    <TableCell className="max-md:hidden">
                      {box.private ? "Private" : "Shared"}
                    </TableCell>
                    <TableCell>
                      <Switch
                        aria-label={`Agents may use ${box.address}`}
                        checked={box.agents ?? false}
                        disabled={
                          busy !== null ||
                          !(box.mine || (box.can_remove && box.agents))
                        }
                        onCheckedChange={(on) =>
                          void change(box, boxes.setAgentUse(box.id, on), {
                            agents: on,
                          })
                        }
                      />
                    </TableCell>
                    {boxes.setReadOnly && (
                      <TableCell>
                        <Switch
                          aria-label={`Only read ${box.address}, never send from it`}
                          checked={box.read_only ?? false}
                          disabled={
                            busy !== null || !(box.mine || box.can_remove)
                          }
                          onCheckedChange={(on) =>
                            void change(box, boxes.setReadOnly!(box.id, on), {
                              read_only: on,
                            })
                          }
                        />
                      </TableCell>
                    )}
                    <TableCell className="text-muted-foreground tabular-nums max-lg:hidden">
                      {box.last_read_at ? when(box.last_read_at) : "Not yet"}
                    </TableCell>
                    <TableCell className="text-right">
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
                    </TableCell>
                  </TableRow>
                );
              })}
            </TableBody>
          </Table>
        </section>
      )}
    </>
  );
}
