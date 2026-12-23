import {
  reasonOf,
  useCanChange,
  useConnecting,
  useHostActions,
  useToast,
  useWhen,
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
  Button,
  Chip,
  CopyButton,
  Field,
  FieldGroup,
  FieldLabel,
  Input,
  Skeleton,
  Switch,
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@shipvoice/sdk-ui/kit";
import { useEffect, useState } from "react";

import type { GithubConnection } from "./host.js";

const PANEL = "rounded-[22px] bg-background p-5 ring-1 ring-black/[.06]";

const RESULT: Record<string, "success" | "warning" | "neutral"> = {
  added: "success",
  failed: "warning",
  skipped: "neutral",
};

type Read = GithubConnection | null | undefined;

/** The webhook: undefined while it is read, null when it could not be. */
function useWebhook(): [Read, (next: GithubConnection) => void] {
  const { github } = useHostActions();
  const [connection, setConnection] = useState<Read>(undefined);
  useEffect(() => {
    if (!github) {
      setConnection(null);
      return;
    }
    let live = true;
    github
      .read()
      .then((c) => live && setConnection(c))
      .catch(() => live && setConnection(null));
    return () => {
      live = false;
    };
    // The host makes its actions once for a page.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  return [connection, setConnection];
}

function Waiting({ failed }: { failed: boolean }) {
  return failed ? (
    <p className={`${PANEL} text-[14px] text-muted-foreground`}>
      The Control Plane did not answer, so the webhook could not be read.
    </p>
  ) : (
    <div className={`${PANEL} flex flex-col gap-3`} aria-busy="true">
      <Skeleton className="h-5 w-40" />
      <Skeleton className="h-12 w-full" />
    </div>
  );
}

/** The one rule today, its switch, and what each delivery did. */
export function Triggers() {
  const { github } = useHostActions();
  const [connection, setConnection] = useWebhook();
  const canChange = useCanChange();
  const toast = useToast();
  const when = useWhen();
  const [busy, setBusy] = useState(false);

  const flip = async (on: boolean): Promise<void> => {
    if (!github) return;
    setBusy(true);
    try {
      const next = await github.switchReleases(on);
      if (next) setConnection(next);
    } catch (e) {
      toast.error(reasonOf(e, "The trigger was not changed. Try again."));
    } finally {
      setBusy(false);
    }
  };

  if (!connection) return <Waiting failed={connection === null} />;
  return (
    <div className="flex flex-col gap-4">
      <div className={`${PANEL} flex items-start justify-between gap-4`}>
        <div className="flex flex-col gap-1">
          <h3 className="text-[15px] font-semibold">Release published</h3>
          <p className="text-[14px] text-muted-foreground">
            Adds the release's title and notes to Knowledge. The posting agent
            writes its next post on X from them. The same release is added once.
          </p>
        </div>
        <Switch
          aria-label="Add each published release to Knowledge"
          checked={connection.releases_to_knowledge}
          disabled={!canChange || busy}
          onCheckedChange={(on) => void flip(on)}
        />
      </div>
      <div className={PANEL}>
        <h3 className="mb-3 text-[15px] font-semibold">Deliveries</h3>
        {connection.deliveries.length === 0 ? (
          <p className="text-[14px] text-muted-foreground">
            Nothing has arrived yet. GitHub sends a ping as soon as the webhook
            is saved.
          </p>
        ) : (
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>When</TableHead>
                <TableHead>Repository</TableHead>
                <TableHead>Event</TableHead>
                <TableHead>Result</TableHead>
                <TableHead>What happened</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {connection.deliveries.map((d) => (
                <TableRow key={d.id}>
                  <TableCell className="whitespace-nowrap tabular-nums">
                    {when(d.received_at)}
                  </TableCell>
                  <TableCell>{d.repository ?? "Unknown"}</TableCell>
                  <TableCell>{d.event}</TableCell>
                  <TableCell>
                    <Chip color={RESULT[d.result] ?? "neutral"}>
                      {d.result}
                    </Chip>
                  </TableCell>
                  <TableCell className="text-muted-foreground">
                    {d.detail}
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        )}
      </div>
    </div>
  );
}

/**
 * The webhook's address, the secret's last four, Replace secret and Remove,
 * and every repository that has delivered to it, each with its own switch.
 */
export function Webhook() {
  const { github } = useHostActions();
  const [connection, setConnection] = useWebhook();
  const { reconnect, connectionChanged } = useConnecting();
  const canChange = useCanChange();
  const toast = useToast();
  const when = useWhen();
  const [confirming, setConfirming] = useState(false);
  const [flipping, setFlipping] = useState<string | null>(null);

  const flip = async (repository: string, on: boolean): Promise<void> => {
    if (!github) return;
    setFlipping(repository);
    try {
      const next = await github.switchRepository(repository, on);
      if (next) setConnection(next);
    } catch (e) {
      toast.error(reasonOf(e, "The repository was not changed. Try again."));
    } finally {
      setFlipping(null);
    }
  };

  const remove = async (): Promise<void> => {
    if (!github) return;
    try {
      await github.remove();
      connectionChanged();
    } catch (e) {
      toast.error(reasonOf(e, "GitHub was not removed. Try again."));
    }
  };

  if (!connection) return <Waiting failed={connection === null} />;
  return (
    <div className="flex flex-col gap-4">
      <div className={`${PANEL} flex flex-col gap-4`}>
        <FieldGroup>
          <Field>
            <FieldLabel htmlFor="github-saved-address">Payload URL</FieldLabel>
            <div className="flex gap-2">
              <Input
                id="github-saved-address"
                readOnly
                value={connection.address}
                className="font-mono"
              />
              <CopyButton
                text={connection.address}
                label="Copy the payload URL"
              />
            </div>
          </Field>
        </FieldGroup>
        <dl className="grid grid-cols-[max-content_1fr] gap-x-6 gap-y-2 text-[14px]">
          <dt className="text-muted-foreground">Secret</dt>
          <dd className="font-mono">ending {connection.last4}</dd>
          <dt className="text-muted-foreground">Connected</dt>
          <dd className="tabular-nums">{when(connection.connected_at)}</dd>
        </dl>
        {canChange && (
          <div className="flex flex-wrap gap-2">
            <Button variant="outline" onClick={reconnect}>
              Replace secret
            </Button>
            <Button variant="outline" onClick={() => setConfirming(true)}>
              Remove
            </Button>
          </div>
        )}
        <AlertDialog open={confirming} onOpenChange={setConfirming}>
          <AlertDialogContent>
            <AlertDialogHeader>
              <AlertDialogTitle>Remove GitHub?</AlertDialogTitle>
              <AlertDialogDescription>
                Deliveries stop being accepted. Releases already in Knowledge
                stay there. Delete the webhook in GitHub too.
              </AlertDialogDescription>
            </AlertDialogHeader>
            <AlertDialogFooter>
              <AlertDialogCancel>Cancel</AlertDialogCancel>
              <AlertDialogAction onClick={() => void remove()}>
                Remove
              </AlertDialogAction>
            </AlertDialogFooter>
          </AlertDialogContent>
        </AlertDialog>
      </div>
      <div className={PANEL}>
        <div className="mb-3 flex flex-col gap-1">
          <h3 className="text-[15px] font-semibold">Repositories</h3>
          <p className="text-[14px] text-muted-foreground">
            Paste the same payload URL and secret into each repository. A
            repository that is off still shows its deliveries, but its releases
            are not added.
          </p>
        </div>
        {connection.repositories.length === 0 ? (
          <p className="text-[14px] text-muted-foreground">
            None yet. Save the webhook in GitHub and the repository shows here
            when its ping arrives.
          </p>
        ) : (
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Repository</TableHead>
                <TableHead>Last delivery</TableHead>
                <TableHead className="text-right">Releases added</TableHead>
                <TableHead className="text-right">Add releases</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {connection.repositories.map((r) => (
                <TableRow key={r.name}>
                  <TableCell className="font-medium">{r.name}</TableCell>
                  <TableCell className="whitespace-nowrap tabular-nums">
                    {when(r.last_delivery_at)}
                  </TableCell>
                  <TableCell className="text-right tabular-nums">
                    {r.added}
                  </TableCell>
                  <TableCell className="text-right">
                    <Switch
                      aria-label={`Add releases from ${r.name}`}
                      checked={r.on}
                      disabled={!canChange || flipping === r.name}
                      onCheckedChange={(on) => void flip(r.name, on)}
                    />
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        )}
      </div>
    </div>
  );
}
