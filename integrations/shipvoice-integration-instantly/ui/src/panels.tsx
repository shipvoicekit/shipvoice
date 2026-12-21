/**
 * Instantly's own tabs: its mailboxes, and its campaigns. The connection, the
 * key, Sync now and Tools stay in the console's header and tabs; everything
 * here is read and changed through Pro's own routes.
 */
import { useProject, useToast } from "@shipvoice/sdk-ui";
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
  Empty,
  EmptyDescription,
  EmptyHeader,
  EmptyTitle,
  Progress,
  Select,
  SelectContent,
  SelectGroup,
  SelectItem,
  SelectTrigger,
  SelectValue,
  Skeleton,
  Spinner,
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
  cn,
} from "@shipvoice/sdk-ui/kit";
import { useEffect, useState, type ReactNode } from "react";

import { CampaignLinks } from "./CampaignLinks.js";
import { Chip, type ChipColor } from "./chip.js";
import { InstantlyCampaignSheet } from "./InstantlyCampaignSheet.js";
import { NewInstantlyCampaign } from "./NewInstantlyCampaign.js";
import {
  useOffers,
  usePro,
  type InstantlyCampaign,
  type InstantlyMailbox,
  type InstantlyState,
} from "./pro.js";

const NOBODY = "nobody";

const WARMUP: Record<
  InstantlyMailbox["warmup"],
  { label: string; color: ChipColor }
> = {
  healthy: { label: "Healthy", color: "success" },
  warming: { label: "Warming up", color: "neutral" },
  paused: { label: "Paused", color: "soft" },
  problem: { label: "Low", color: "warning" },
};

const CAMPAIGN: Record<
  InstantlyCampaign["status"],
  { label: string; color: ChipColor }
> = {
  active: { label: "Active", color: "success" },
  paused: { label: "Paused", color: "neutral" },
  draft: { label: "Draft", color: "soft" },
  completed: { label: "Completed", color: "soft" },
};

function rate(c: InstantlyCampaign): string {
  return c.sent ? `${((c.replies / c.sent) * 100).toFixed(1)}%` : "—";
}

/** The workspace as Pro reads it, and a way to change the copy shown. */
function useInstantly(): {
  state: InstantlyState | null;
  put: (value: InstantlyState) => void;
  problem: string | null;
} {
  const { readInstantly } = usePro();
  const project = useProject();
  const [state, setState] = useState<{
    project: string;
    value: InstantlyState;
  } | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  useEffect(() => {
    let live = true;
    readInstantly(project.id)
      .then((value) => live && setState({ project: project.id, value }))
      .catch(() => live && setProblem("Instantly could not be read."));
    return () => {
      live = false;
    };
  }, [readInstantly, project.id]);
  return {
    state: state?.project === project.id ? state.value : null,
    put: (value) => setState({ project: project.id, value }),
    problem,
  };
}

/** What a tab shows before Instantly is read, when it cannot be, or is not connected. */
function Waiting({
  state,
  problem,
  children,
}: {
  state: InstantlyState | null;
  problem: string | null;
  children: (state: InstantlyState) => ReactNode;
}) {
  if (problem) {
    return (
      <Alert variant="destructive">
        <AlertDescription>{problem}</AlertDescription>
      </Alert>
    );
  }
  if (state === null) {
    return (
      <div
        aria-busy="true"
        aria-label="Loading"
        className="flex flex-col gap-2"
      >
        <Skeleton className="h-16 w-full rounded-[14px]" />
        <Skeleton className="h-16 w-full rounded-[14px]" />
      </div>
    );
  }
  if (!state.connected) {
    return (
      <Empty className="border border-dashed">
        <EmptyHeader>
          <EmptyTitle>Instantly is not connected</EmptyTitle>
          <EmptyDescription>
            Connect it with an API key. Its mailboxes and campaigns show here,
            and replies land in the Inbox within two minutes.
          </EmptyDescription>
        </EmptyHeader>
      </Empty>
    );
  }
  return (
    <div className="flex flex-col gap-4">
      {state.problem && (
        <Alert variant="destructive">
          <AlertDescription>{state.problem}</AlertDescription>
        </Alert>
      )}
      {children(state)}
    </div>
  );
}

/** The Mailboxes tab: each sending mailbox, who it sends as, and how it is doing. */
export function MailboxesPanel() {
  const { setSendsAs } = usePro();
  const offers = useOffers();
  const project = useProject();
  const toast = useToast();
  const { state, put, problem } = useInstantly();
  const [busy, setBusy] = useState<string | null>(null);

  async function pick(
    current: InstantlyState,
    box: InstantlyMailbox,
    personId: string,
  ) {
    setBusy(`sends-${box.id}`);
    try {
      const id = personId === NOBODY ? null : personId;
      await setSendsAs(project.id, box.id, id);
      put({
        ...current,
        mailboxes: current.mailboxes.map((b) =>
          b.id === box.id
            ? {
                ...b,
                sends_as_id: id,
                sends_as_name:
                  current.people.find((p) => p.id === id)?.name ?? null,
              }
            : b,
        ),
      });
    } catch (e) {
      toast.error(
        e instanceof Error ? e.message : "The mailbox could not be changed.",
      );
    } finally {
      setBusy(null);
    }
  }

  return (
    <Waiting state={state} problem={problem}>
      {(current) => (
        <Mailboxes
          boxes={current.mailboxes}
          people={current.people}
          senders={offers.senders}
          busy={busy}
          onPick={(box, id) => void pick(current, box, id)}
        />
      )}
    </Waiting>
  );
}

/** The Campaigns tab: every campaign, and making, opening, starting and pausing one. */
export function CampaignsPanel() {
  const { listInstantlyCampaigns, runInstantlyCampaign } = usePro();
  const offers = useOffers();
  const project = useProject();
  const toast = useToast();
  const { state, put, problem } = useInstantly();
  const connected = state?.connected ?? false;
  const [listed, setListed] = useState<InstantlyCampaign[] | null>(null);
  const [failed, setFailed] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [running, setRunning] = useState<InstantlyCampaign | null>(null);
  const [making, setMaking] = useState(false);
  const [linking, setLinking] = useState(false);
  const [opened, setOpened] = useState<InstantlyCampaign | null>(null);

  useEffect(() => {
    if (!connected) return;
    let live = true;
    listInstantlyCampaigns(project.id)
      .then((list) => live && setListed(list))
      .catch(() => live && setFailed("The campaigns could not be read."));
    return () => {
      live = false;
    };
  }, [listInstantlyCampaigns, project.id, connected]);

  async function run(c: InstantlyCampaign): Promise<void> {
    setBusy(`run-${c.id}`);
    try {
      const next = await runInstantlyCampaign(
        project.id,
        c.id,
        c.status === "active" ? "pause" : "start",
      );
      setListed((list) =>
        (list ?? []).map((x) => (x.id === next.id ? next : x)),
      );
      setRunning(null);
    } catch (e) {
      toast.error(
        e instanceof Error ? e.message : "Instantly did not take that.",
      );
    } finally {
      setBusy(null);
    }
  }

  return (
    <Waiting state={state} problem={problem ?? failed}>
      {(current) => (
        <>
          {listed === null ? (
            <div
              aria-busy="true"
              aria-label="Loading campaigns"
              className="flex flex-col gap-2"
            >
              <Skeleton className="h-10 w-full rounded-[10px]" />
              <Skeleton className="h-10 w-full rounded-[10px]" />
            </div>
          ) : listed.length === 0 ? (
            <Empty className="border border-dashed">
              <EmptyHeader>
                <EmptyTitle>No campaigns yet</EmptyTitle>
                <EmptyDescription>
                  Start one here, or in Instantly. Either shows here.
                </EmptyDescription>
              </EmptyHeader>
              <Button onClick={() => setMaking(true)}>New campaign</Button>
            </Empty>
          ) : (
            <>
              <div className="flex items-center justify-between gap-4">
                <p className="text-[13px] text-muted-foreground">
                  Open a campaign to pick its mailboxes, add people, write its
                  steps and start it.
                </p>
                <div className="flex items-center gap-2">
                  {offers.links && (
                    <Button
                      size="sm"
                      variant="outline"
                      onClick={() => setLinking(true)}
                    >
                      {current.links
                        ? `Links: ${current.links.variable}`
                        : "Links per person"}
                    </Button>
                  )}
                  <Button size="sm" onClick={() => setMaking(true)}>
                    New campaign
                  </Button>
                </div>
              </div>
              <div className="overflow-hidden rounded-[18px] ring-1 ring-black/[.06]">
                <Table aria-label="Instantly campaigns">
                  <TableHeader>
                    <TableRow className="hover:bg-transparent">
                      <TableHead className="pl-5">Campaign</TableHead>
                      <TableHead>Status</TableHead>
                      <TableHead className="text-right">Leads</TableHead>
                      <TableHead className="text-right">Sent</TableHead>
                      <TableHead className="text-right">Replies</TableHead>
                      <TableHead className="text-right">Reply rate</TableHead>
                      <TableHead />
                    </TableRow>
                  </TableHeader>
                  <TableBody>
                    {listed.map((c) => (
                      <TableRow key={c.id} className="h-14">
                        <TableCell className="pl-5 font-medium">
                          <Button
                            variant="link"
                            className="h-auto p-0 text-foreground"
                            onClick={() => setOpened(c)}
                          >
                            {c.name}
                          </Button>
                        </TableCell>
                        <TableCell>
                          <Chip
                            variant="caption"
                            color={CAMPAIGN[c.status].color}
                          >
                            {CAMPAIGN[c.status].label}
                          </Chip>
                        </TableCell>
                        <TableCell className="text-right tabular-nums">
                          {c.leads.toLocaleString()}
                        </TableCell>
                        <TableCell className="text-right tabular-nums">
                          {c.sent.toLocaleString()}
                        </TableCell>
                        <TableCell className="text-right tabular-nums">
                          {c.replies.toLocaleString()}
                        </TableCell>
                        <TableCell className="text-right tabular-nums">
                          {rate(c)}
                        </TableCell>
                        <TableCell className="pr-4 text-right">
                          {c.status !== "completed" && (
                            <Button
                              variant="outline"
                              size="sm"
                              disabled={busy !== null}
                              onClick={() => setRunning(c)}
                            >
                              {c.status === "active" ? "Pause" : "Start"}
                            </Button>
                          )}
                        </TableCell>
                      </TableRow>
                    ))}
                  </TableBody>
                </Table>
              </div>
            </>
          )}
          <NewInstantlyCampaign
            projectId={project.id}
            mailboxes={current.mailboxes}
            open={making}
            onOpenChange={setMaking}
            onCreated={(made) => {
              setListed((list) => [...(list ?? []), made]);
              setOpened(made);
            }}
          />
          <CampaignLinks
            key={linking ? "open" : "shut"}
            projectId={project.id}
            links={current.links ?? null}
            open={linking}
            onOpenChange={setLinking}
            onSaved={put}
          />
          <InstantlyCampaignSheet
            key={opened?.id ?? "none"}
            projectId={project.id}
            campaign={opened}
            mailboxes={current.mailboxes}
            onOpenChange={(o) => !o && setOpened(null)}
            onChanged={(c) =>
              setListed(
                (list) =>
                  list &&
                  list.map((x) =>
                    x.id === c.id
                      ? { ...x, status: c.status, leads: c.leads }
                      : x,
                  ),
              )
            }
          />
          <AlertDialog
            open={running !== null}
            onOpenChange={(o) => !o && busy === null && setRunning(null)}
          >
            <AlertDialogContent>
              <AlertDialogHeader>
                <AlertDialogTitle>
                  {running?.status === "active" ? "Pause" : "Start"}{" "}
                  {running?.name}?
                </AlertDialogTitle>
                <AlertDialogDescription>
                  {running?.status === "active"
                    ? "Instantly stops sending its steps until it is started again. Replies are still read."
                    : "Instantly sends its steps to its leads from the mailboxes it names, starting at its next send window."}
                </AlertDialogDescription>
              </AlertDialogHeader>
              <AlertDialogFooter>
                <AlertDialogCancel>Cancel</AlertDialogCancel>
                <AlertDialogAction
                  onClick={(e) => {
                    e.preventDefault();
                    if (running) void run(running);
                  }}
                >
                  {busy?.startsWith("run-") && (
                    <Spinner data-icon="inline-start" />
                  )}
                  {running?.status === "active" ? "Pause" : "Start"}
                </AlertDialogAction>
              </AlertDialogFooter>
            </AlertDialogContent>
          </AlertDialog>
        </>
      )}
    </Waiting>
  );
}

function Mailboxes({
  boxes,
  people,
  senders,
  busy,
  onPick,
}: {
  boxes: InstantlyMailbox[];
  people: InstantlyState["people"];
  /** The host keeps who each mailbox sends as. */
  senders: boolean;
  busy: string | null;
  onPick: (box: InstantlyMailbox, personId: string) => void;
}): React.JSX.Element {
  if (boxes.length === 0) {
    return (
      <Empty className="border border-dashed">
        <EmptyHeader>
          <EmptyTitle>The workspace has no sending mailboxes</EmptyTitle>
          <EmptyDescription>
            Add them in Instantly. They show here at the next read.
          </EmptyDescription>
        </EmptyHeader>
      </Empty>
    );
  }
  const sent = boxes.reduce((n, b) => n + b.sent_today, 0);
  const limit = boxes.reduce((n, b) => n + (b.daily_limit ?? 0), 0);
  const stopped = boxes.filter((b) => b.problem);
  // Grouped by the person each sends as, so each person's share reads at a glance.
  const sorted = [...boxes].sort((a, b) =>
    (a.sends_as_name ?? "\uffff").localeCompare(b.sends_as_name ?? "\uffff"),
  );
  return (
    <div className="flex flex-col gap-4">
      {stopped.length > 0 && (
        <Alert variant="destructive">
          <AlertDescription>
            {stopped.length === 1
              ? `${stopped[0]!.address} has stopped sending. ${stopped[0]!.problem}`
              : `${stopped.length} mailboxes have stopped sending. Reconnect them in Instantly.`}
          </AlertDescription>
        </Alert>
      )}
      {limit > 0 && (
        <div className="flex items-center gap-3 text-[13px]">
          <span className="text-muted-foreground">Sent today</span>
          <Progress
            value={Math.min(100, (sent / limit) * 100)}
            aria-label="Sent today"
            className="h-1.5 max-w-60"
          />
          <span className="tabular-nums">
            {sent} of {limit}
          </span>
        </div>
      )}
      <div className="overflow-hidden rounded-[18px] ring-1 ring-black/[.06]">
        <Table aria-label="Sending mailboxes">
          <TableHeader>
            <TableRow className="hover:bg-transparent">
              <TableHead className="pl-5">Mailbox</TableHead>
              {senders && <TableHead>Sends as</TableHead>}
              <TableHead>Warm-up</TableHead>
              <TableHead className="text-right">Sent today</TableHead>
              <TableHead className="text-right">Replies, 7 days</TableHead>
              <TableHead className="pr-5 text-right">Campaigns</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {sorted.map((box) => (
              <TableRow key={box.id} className="h-14">
                <TableCell className="pl-5">
                  <span
                    className={cn(
                      "font-medium",
                      box.problem && "text-muted-foreground",
                    )}
                  >
                    {box.address}
                  </span>
                </TableCell>
                {senders && (
                  <TableCell>
                    <Select
                      value={box.sends_as_id ?? NOBODY}
                      disabled={busy !== null}
                      onValueChange={(v) => onPick(box, v)}
                    >
                      <SelectTrigger
                        size="sm"
                        aria-label={`${box.address} sends as`}
                        className="w-40"
                      >
                        <SelectValue />
                      </SelectTrigger>
                      <SelectContent>
                        <SelectGroup>
                          <SelectItem value={NOBODY}>Nobody yet</SelectItem>
                          {people.map((p) => (
                            <SelectItem key={p.id} value={p.id}>
                              {p.name}
                            </SelectItem>
                          ))}
                        </SelectGroup>
                      </SelectContent>
                    </Select>
                  </TableCell>
                )}
                <TableCell>
                  {box.problem ? (
                    <Chip variant="caption" color="warning">
                      Stopped
                    </Chip>
                  ) : (
                    <Chip variant="caption" color={WARMUP[box.warmup].color}>
                      {WARMUP[box.warmup].label}
                      {box.warmup_score != null && ` ${box.warmup_score}`}
                    </Chip>
                  )}
                </TableCell>
                <TableCell className="text-right tabular-nums">
                  {box.sent_today}
                  {box.daily_limit != null && (
                    <span className="text-muted-foreground">
                      {" "}
                      / {box.daily_limit}
                    </span>
                  )}
                </TableCell>
                <TableCell className="text-right tabular-nums">
                  {box.replies_7d}
                </TableCell>
                <TableCell className="pr-5 text-right tabular-nums">
                  {box.campaigns}
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </div>
    </div>
  );
}
