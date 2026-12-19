import { useEffect, useState } from "react";
import {
  AccountBlock,
  ToolsBlock,
  useConnection,
  useHostApi,
} from "@shipvoice/sdk-ui";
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
  Tabs,
  TabsContent,
  TabsList,
  TabsTrigger,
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

function OverviewTab() {
  const loaded = useRoute<Overview>("/overview");
  if (loaded === null) return <Loading />;
  if ("error" in loaded)
    return <Failed what="the overview" error={loaded.error} />;
  const { alerts, campaign } = loaded.data;
  const state = ALERT_STATES[alerts?.state ?? "off"] ?? ALERT_STATES.off!;
  return (
    <div className="flex flex-col gap-4">
      <Card>
        <CardHeader>
          <CardTitle className="flex items-center gap-2">
            New-contact alerts
            <Badge variant={state.tone}>{state.label}</Badge>
          </CardTitle>
          <CardDescription>
            {campaign
              ? `Each new contact in Bigin with a number joins ${campaign}.`
              : "No campaign is set, so new contacts in Bigin are not called. Pick one in Account."}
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
      <AccountBlock />
    </div>
  );
}

function PipelinesTab() {
  const loaded = useRoute<Pipelines>("/pipelines");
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
            Pipelines made in Bigin show here, read live each time you open this
            tab.
          </EmptyDescription>
        </EmptyHeader>
      </Empty>
    );
  }
  return (
    <div className="flex flex-col gap-4">
      {pipelines.map((pipeline) => (
        <Card key={pipeline.id}>
          <CardHeader>
            <CardTitle>{pipeline.name}</CardTitle>
          </CardHeader>
          <CardContent>
            <Table aria-label={`${pipeline.name} stages`}>
              <TableHeader>
                <TableRow>
                  <TableHead className="w-48">Sub-pipeline</TableHead>
                  <TableHead>Stages, in order</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {pipeline.subs.map((sub) => (
                  <TableRow key={sub.name}>
                    <TableCell className="font-medium">{sub.name}</TableCell>
                    <TableCell>
                      <ol className="flex flex-wrap gap-1.5">
                        {sub.stages.map((stage) => (
                          <li key={stage}>
                            <Badge variant="outline">{stage}</Badge>
                          </li>
                        ))}
                      </ol>
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </CardContent>
        </Card>
      ))}
    </div>
  );
}

const WHEN = new Intl.DateTimeFormat(undefined, {
  dateStyle: "medium",
  timeStyle: "short",
});

function what(module: string, operation: string): string {
  const kind =
    module === "Pipelines" ? "deals" : module.toLowerCase() || "records";
  const done =
    { insert: "added", update: "changed", delete: "deleted" }[operation] ??
    operation;
  return `${kind[0]?.toUpperCase()}${kind.slice(1)} ${done}`;
}

function ActivityTab() {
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
    <Table aria-label="Recent alerts">
      <TableHeader>
        <TableRow>
          <TableHead>When</TableHead>
          <TableHead>What</TableHead>
          <TableHead className="text-right">Records</TableHead>
          <TableHead className="text-right">Leads added</TableHead>
        </TableRow>
      </TableHeader>
      <TableBody>
        {events.map((event, index) => (
          <TableRow key={`${event.at}-${index}`}>
            <TableCell className="tabular-nums">
              {WHEN.format(new Date(event.at))}
            </TableCell>
            <TableCell>{what(event.module, event.operation)}</TableCell>
            <TableCell className="text-right tabular-nums">
              {event.records}
            </TableCell>
            <TableCell className="text-right tabular-nums">
              {event.leads_added}
            </TableCell>
          </TableRow>
        ))}
      </TableBody>
    </Table>
  );
}

/** Bigin's page in the console. */
export function Page() {
  const connection = useConnection();
  if (connection === null) {
    return <AccountBlock />;
  }
  return (
    <Tabs defaultValue="overview" className="flex flex-col gap-4">
      <TabsList>
        <TabsTrigger value="overview">Overview</TabsTrigger>
        <TabsTrigger value="pipelines">Pipelines</TabsTrigger>
        <TabsTrigger value="activity">Activity</TabsTrigger>
        <TabsTrigger value="tools">Tools</TabsTrigger>
      </TabsList>
      <TabsContent value="overview">
        <OverviewTab />
      </TabsContent>
      <TabsContent value="pipelines">
        <PipelinesTab />
      </TabsContent>
      <TabsContent value="activity">
        <ActivityTab />
      </TabsContent>
      <TabsContent value="tools">
        <ToolsBlock />
      </TabsContent>
    </Tabs>
  );
}
