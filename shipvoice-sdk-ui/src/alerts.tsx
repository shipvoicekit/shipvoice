/**
 * What an integration the host's alerts post to (Slack, Teams, Discord) shows:
 * two tabs, the alerts that post there and every message they sent, and the
 * dialog that connects one channel. The rules are the host's own; these read
 * them through the 'alerts' action and keep nothing.
 */
import { Bell, History } from "lucide-react";
import { useEffect, useState, type ReactNode } from "react";

import type { AlertDelivery, PostingAlert } from "./actions.js";
import type { ConnectProps, IntegrationTab } from "./contract.js";
import {
  HostLink,
  reasonOf,
  useCanChange,
  useConnection,
  useHostActions,
  useProject,
  useToast,
  useWhen,
} from "./host.js";
import { Button } from "./kit/button.js";
import { Chip } from "./kit/chip.js";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "./kit/dialog.js";
import { Skeleton } from "./kit/skeleton.js";
import { Switch } from "./kit/switch.js";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "./kit/table.js";

const PANEL = "rounded-[22px] bg-background p-5 ring-1 ring-black/[.06]";

const KIND: Record<AlertDelivery["kind"], string> = {
  fired: "Fired",
  repeat: "Reminder",
  resolved: "All clear",
};

type Posting = { alerts: PostingAlert[]; deliveries: AlertDelivery[] };

/** What posts to a channel: undefined while it is read, null when it could not be. */
function usePosting(channel: string): [Posting | null | undefined, (next: Posting) => void] {
  const { alerts } = useHostActions();
  const [posting, setPosting] = useState<Posting | null | undefined>(undefined);
  useEffect(() => {
    if (!alerts) {
      setPosting(null);
      return;
    }
    let live = true;
    alerts
      .posting(channel)
      .then((p) => live && setPosting(p))
      .catch(() => live && setPosting(null));
    return () => {
      live = false;
    };
    // The host makes its actions once for a page.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [channel]);
  return [posting, setPosting];
}

function Waiting({ failed }: { failed: boolean }) {
  return failed ? (
    <p className={`${PANEL} text-[14px] text-muted-foreground`}>
      The Control Plane did not answer, so the alerts could not be read.
    </p>
  ) : (
    <div className={`${PANEL} flex flex-col gap-3`} aria-busy="true">
      <Skeleton className="h-5 w-40" />
      <Skeleton className="h-12 w-full" />
      <Skeleton className="h-12 w-full" />
    </div>
  );
}

function Alerts({ channel, name }: { channel: string; name: string }) {
  const [posting, setPosting] = usePosting(channel);
  const [busy, setBusy] = useState<string | null>(null);
  const { alerts } = useHostActions();
  const where = useConnection()?.name ?? name;
  const canChange = useCanChange();
  const toast = useToast();
  const when = useWhen();

  async function turn(alert: PostingAlert, on: boolean): Promise<void> {
    if (!alerts || !posting) return;
    setBusy(alert.id);
    try {
      await alerts.turn(alert.id, on);
      setPosting({
        ...posting,
        alerts: posting.alerts.map((a) => (a.id === alert.id ? { ...a, on } : a)),
      });
    } catch (e) {
      toast.error(reasonOf(e, "The alert was not changed. Try again."));
    } finally {
      setBusy(null);
    }
  }

  if (!posting) return <Waiting failed={posting === null} />;
  return (
    <div className={PANEL}>
      <div className="mb-3 flex flex-wrap items-start justify-between gap-3">
        <div className="flex flex-col gap-1">
          <h3 className="text-[15px] font-semibold">Alerts that post to {where}</h3>
          <p className="text-[14px] text-muted-foreground">
            A rule posts here when {name} is one of its recipients.
          </p>
        </div>
        {canChange && (
          <Button variant="outline" asChild>
            <HostLink to="alerts">New alert rule</HostLink>
          </Button>
        )}
      </div>
      {posting.alerts.length === 0 ? (
        <p className="text-[14px] text-muted-foreground">
          No alert posts here yet. Add {name} as a recipient on a rule in Alerts.
        </p>
      ) : (
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>Alert</TableHead>
              <TableHead>When it fires</TableHead>
              <TableHead>Last fired</TableHead>
              <TableHead className="text-right">On</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {posting.alerts.map((a) => (
              <TableRow key={a.id}>
                <TableCell className="font-medium">
                  <HostLink to={{ alert: a.id }} className="hover:underline">
                    {a.name}
                  </HostLink>
                </TableCell>
                <TableCell className="text-muted-foreground">{a.when}</TableCell>
                <TableCell className="whitespace-nowrap text-muted-foreground tabular-nums">
                  {a.last_fired_at ? when(a.last_fired_at) : "Never"}
                </TableCell>
                <TableCell className="text-right">
                  <Switch
                    aria-label={`${a.name} on`}
                    checked={a.on}
                    disabled={!canChange || busy === a.id}
                    onCheckedChange={(on) => void turn(a, on)}
                  />
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      )}
    </div>
  );
}

function Deliveries({ channel, name }: { channel: string; name: string }) {
  const [posting] = usePosting(channel);
  const when = useWhen();
  if (!posting) return <Waiting failed={posting === null} />;
  return (
    <div className={PANEL}>
      <h3 className="mb-3 text-[15px] font-semibold">Deliveries</h3>
      {posting.deliveries.length === 0 ? (
        <p className="text-[14px] text-muted-foreground">
          Nothing has posted to {name} yet. Each time an alert fires, reminds or clears, it shows
          here.
        </p>
      ) : (
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>When</TableHead>
              <TableHead>Alert</TableHead>
              <TableHead>Message</TableHead>
              <TableHead>Result</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {posting.deliveries.map((d, i) => (
              <TableRow key={`${d.alert}-${d.at}-${d.kind}-${i}`}>
                <TableCell className="whitespace-nowrap tabular-nums">{when(d.at)}</TableCell>
                <TableCell className="font-medium">{d.alert}</TableCell>
                <TableCell className="text-muted-foreground">{KIND[d.kind]}</TableCell>
                <TableCell>
                  {d.delivered ? (
                    <Chip color="success">Delivered</Chip>
                  ) : (
                    <span className="flex flex-wrap items-center gap-2">
                      <Chip color="warning">Not delivered</Chip>
                      {d.error && (
                        <span className="text-[13px] text-muted-foreground">{d.error}</span>
                      )}
                    </span>
                  )}
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      )}
    </div>
  );
}

/** The two tabs of an integration alerts post to. 'channel' is its id, 'name' what people call it. */
export function alertTabs(channel: string, name: string): IntegrationTab[] {
  return [
    {
      id: "alerts",
      label: "Alerts",
      icon: Bell,
      Panel: () => <Alerts channel={channel} name={name} />,
    },
    {
      id: "deliveries",
      label: "Deliveries",
      icon: History,
      Panel: () => <Deliveries channel={channel} name={name} />,
    },
  ];
}

/** The dialog that connects a channel: whose it is, then the integration's own form. */
export function ConnectFrame({
  title,
  posts,
  open,
  onOpenChange,
  logo,
  children,
}: Omit<ConnectProps, "onConnected"> & {
  title: string;
  /** Where the project's alerts post: "to its channels". */
  posts: string;
  children: ReactNode;
}) {
  const project = useProject();
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="grid-cols-1 gap-6 sm:max-w-lg">
        <DialogHeader className="gap-3">
          <div className="flex items-center gap-3 pr-8">
            {logo}
            <DialogTitle className="flex-1 text-[17px] font-semibold tracking-[-0.01em]">
              {title}
            </DialogTitle>
            <Chip variant="caption" color="neutral">
              {project.name}
            </Chip>
          </div>
          <DialogDescription className="text-[13px] leading-snug">
            Connected for {project.name} only. Its alerts post {posts}.
          </DialogDescription>
        </DialogHeader>
        {children}
      </DialogContent>
    </Dialog>
  );
}

/** Connects a channel through the host, holding the refusal in the vendor's or the host's words. */
export function useConnectChannel(
  channel: string,
  { unreachable, onDone }: { unreachable: string; onDone: (name: string) => void },
): {
  connect: (values: Record<string, string>) => Promise<void>;
  busy: boolean;
  problem: string | null;
  setProblem: (problem: string | null) => void;
} {
  const { alerts } = useHostActions();
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  async function connect(values: Record<string, string>): Promise<void> {
    if (!alerts) return;
    setBusy(true);
    setProblem(null);
    try {
      onDone((await alerts.connect(channel, values)).name);
    } catch (e) {
      setProblem(reasonOf(e, unreachable));
    } finally {
      setBusy(false);
    }
  }
  return { connect, busy, problem, setProblem };
}
