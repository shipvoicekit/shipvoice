import { useEffect, useState } from "react";
import { useHostApi } from "@shipvoice/sdk-ui";
import {
  Alert,
  AlertDescription,
  AlertTitle,
  Badge,
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
  Empty,
  EmptyDescription,
  EmptyHeader,
  EmptyTitle,
  Skeleton,
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@shipvoice/sdk-ui/kit";

/** What the Python half's routes answer (shipvoice_integrations.bigin.pages). */
export interface Overview {
  alerts: { state: string | null; problem: string | null } | null;
  campaign: string | null;
}

export interface Pipelines {
  pipelines: {
    id: string;
    name: string;
    subs: { name: string; stages: string[] }[];
  }[];
  problem: string | null;
}

export interface Activity {
  events: {
    at: string;
    module: string;
    operation: string;
    records: number;
    leads_added: number;
  }[];
}

type Loaded<T> = { data: T } | { error: string } | null;

function useRoute<T>(path: string): Loaded<T> {
  const api = useHostApi();
  const [loaded, setLoaded] = useState<Loaded<T>>(null);
  useEffect(() => {
    let live = true;
    api.get<T>(path).then(
      (data) => live && setLoaded({ data }),
      (error: unknown) =>
        live &&
        setLoaded({
          error: error instanceof Error ? error.message : String(error),
        }),
    );
    return () => {
      live = false;
    };
  }, [api, path]);
  return loaded;
}

function Loading() {
  return (
    <div className="flex flex-col gap-3" aria-busy="true">
      <Skeleton className="h-6 w-48" />
      <Skeleton className="h-24 w-full" />
    </div>
  );
}

function Failed({ what, error }: { what: string; error: string }) {
  return (
    <Alert variant="destructive">
      <AlertTitle>Could not load {what}</AlertTitle>
      <AlertDescription>{error}</AlertDescription>
    </Alert>
  );
}

const ALERT_STATES: Record<
  string,
  { label: string; tone: "success" | "warning" | "destructive" }
> = {
  active: { label: "On", tone: "success" },
  refused: { label: "Refused by Bigin", tone: "destructive" },
  off: { label: "Off", tone: "warning" },
};

/** Bigin's side of the two-way sync: what comes in, what goes out, its pipelines. */
export function SyncPanel() {
  const overview = useRoute<Overview>("/overview");
  const pipelines = useRoute<Pipelines>("/pipelines");
  if (overview === null) return <Loading />;
  if ("error" in overview)
    return <Failed what="the sync" error={overview.error} />;
  const { alerts, campaign } = overview.data;
  const state = ALERT_STATES[alerts?.state ?? "off"] ?? ALERT_STATES.off!;
  return (
    <div className="flex flex-col gap-4">
      <Card>
        <CardHeader>
          <CardTitle className="flex items-center gap-2">
            From Bigin
            <Badge variant={state.tone}>{state.label}</Badge>
          </CardTitle>
          <CardDescription>
            {campaign
              ? `Bigin tells ShipVoice when a contact or deal changes. Each new contact with a number joins ${campaign}.`
              : "Bigin tells ShipVoice when a contact or deal changes. No campaign is set, so new contacts are not called; pick one in Account."}
          </CardDescription>
        </CardHeader>
        {alerts?.problem && (
          <CardContent>
            <Alert variant="destructive">
              <AlertTitle>Bigin is not sending alerts</AlertTitle>
              <AlertDescription>{alerts.problem}</AlertDescription>
            </Alert>
          </CardContent>
        )}
      </Card>
      <Card>
        <CardHeader>
          <CardTitle>To Bigin</CardTitle>
          <CardDescription>
            Each finished call is written to the caller&apos;s record with a
            note. Agents open and move deals with the tools.
          </CardDescription>
        </CardHeader>
      </Card>
      <PipelinesCard loaded={pipelines} />
    </div>
  );
}

function PipelinesCard({ loaded }: { loaded: Loaded<Pipelines> }) {
  if (loaded === null) return <Loading />;
  if ("error" in loaded)
    return <Failed what="pipelines" error={loaded.error} />;
  const { pipelines, problem } = loaded.data;
  if (problem) return <Failed what="pipelines from Bigin" error={problem} />;
  if (pipelines.length === 0) {
    return (
      <Empty>
        <EmptyHeader>
          <EmptyTitle>No team pipelines in Bigin</EmptyTitle>
          <EmptyDescription>
            Pipelines made in Bigin show here, read live.
          </EmptyDescription>
        </EmptyHeader>
      </Empty>
    );
  }
  return (
    <Card>
      <CardHeader>
        <CardTitle>Pipelines</CardTitle>
        <CardDescription>
          Read live from Bigin, each stage in order.
        </CardDescription>
      </CardHeader>
      <CardContent className="flex flex-col gap-5">
        {pipelines.map((pipeline) => (
          <Table
            key={pipeline.id}
            aria-label={`${pipeline.name} stages`}
            className="table-fixed"
          >
            <TableHeader>
              <TableRow>
                <TableHead className="hidden whitespace-normal sm:table-cell sm:w-48">
                  {pipeline.name}
                </TableHead>
                <TableHead className="whitespace-normal">
                  <span className="sm:hidden">{pipeline.name}</span>
                  <span className="hidden sm:inline">Stages</span>
                </TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {pipeline.subs.map((sub) => (
                <TableRow key={sub.name}>
                  <TableCell className="hidden whitespace-normal align-top font-medium sm:table-cell">
                    {sub.name}
                  </TableCell>
                  <TableCell className="whitespace-normal">
                    <p className="mb-2 font-medium sm:hidden">{sub.name}</p>
                    <ol className="flex flex-wrap gap-1.5">
                      {sub.stages.map((stage) => (
                        <li key={stage}>
                          <Badge variant="secondary">{stage}</Badge>
                        </li>
                      ))}
                    </ol>
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        ))}
      </CardContent>
    </Card>
  );
}

const WHEN = new Intl.DateTimeFormat(undefined, {
  month: "short",
  day: "numeric",
  hour: "numeric",
  minute: "2-digit",
});

function what(module: string, operation: string): string {
  const kind =
    module === "Pipelines" ? "deals" : module.toLowerCase() || "records";
  const done =
    { insert: "added", update: "changed", delete: "deleted" }[operation] ??
    operation;
  return `${kind[0]?.toUpperCase()}${kind.slice(1)} ${done}`;
}

/** The latest alerts Bigin sent. */
export function ActivityPanel() {
  const loaded = useRoute<Activity>("/activity");
  if (loaded === null) return <Loading />;
  if ("error" in loaded) return <Failed what="activity" error={loaded.error} />;
  const { events } = loaded.data;
  if (events.length === 0) {
    return (
      <Empty>
        <EmptyHeader>
          <EmptyTitle>No alerts yet</EmptyTitle>
          <EmptyDescription>
            Bigin sends one when a contact or a deal changes. The latest 20 show
            here.
          </EmptyDescription>
        </EmptyHeader>
      </Empty>
    );
  }
  return (
    <Card>
      <CardHeader>
        <CardTitle>Alerts from Bigin</CardTitle>
        <CardDescription>The latest 20, newest first.</CardDescription>
      </CardHeader>
      <CardContent>
        <Table aria-label="Recent alerts">
          <TableHeader>
            <TableRow>
              <TableHead className="whitespace-normal">When</TableHead>
              <TableHead className="whitespace-normal">What</TableHead>
              <TableHead className="hidden text-right sm:table-cell">
                Records
              </TableHead>
              <TableHead className="text-right">Leads</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {events.map((event, index) => (
              <TableRow key={`${event.at}-${index}`}>
                <TableCell className="whitespace-normal tabular-nums">
                  {WHEN.format(new Date(event.at))}
                </TableCell>
                <TableCell className="whitespace-normal">
                  {what(event.module, event.operation)}
                </TableCell>
                <TableCell className="hidden text-right tabular-nums sm:table-cell">
                  {event.records}
                </TableCell>
                <TableCell className="text-right tabular-nums">
                  {event.leads_added}
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </CardContent>
    </Card>
  );
}
