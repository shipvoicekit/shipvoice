import { RefreshCw } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { reasonOf, useHostApi, useToast, useWhen } from "@shipvoice/sdk-ui";
import {
  Alert,
  AlertDescription,
  AlertTitle,
  Button,
  Select,
  SelectContent,
  SelectGroup,
  SelectItem,
  SelectTrigger,
  SelectValue,
  Skeleton,
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@shipvoice/sdk-ui/kit";

import { DealChart } from "./chart.js";

/** What the Python half's '/overview' route answers, read from Bigin live. */
export interface Overview {
  /** What needs attention, in plain words; null when all is well. */
  problem: { title: string; detail: string } | null;
  /** When Bigin was read; null when it could not be. */
  read_at: string | null;
  /** Deals added in the period. */
  new: number;
  days: { day: string; deals: number }[];
  /** Each pipeline kept in step, or each part of one split into several. */
  pipelines: {
    id: string;
    name: string;
    sub: string | null;
    new: number;
    updated: number;
    /** The last change in the period; null when there was none. */
    changed_at: string | null;
  }[];
}

const PANEL = "rounded-[22px] bg-background p-5 ring-1 ring-black/[.06]";
const PERIODS = [
  { value: "7", label: "Last 7 days" },
  { value: "14", label: "Last 14 days" },
  { value: "30", label: "Last 30 days" },
];

/** New deals over a period, and each pipeline's part in it. */
export function OverviewPanel() {
  const api = useHostApi();
  const when = useWhen();
  const toast = useToast();
  const [period, setPeriod] = useState("7");
  const [read, setRead] = useState<Overview | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [reading, setReading] = useState(false);

  const ask = useCallback(() => {
    const zone = Intl.DateTimeFormat().resolvedOptions().timeZone;
    return api.get<Overview>(
      `/overview?days=${period}&zone=${encodeURIComponent(zone)}`,
    );
  }, [api, period]);

  useEffect(() => {
    let live = true;
    ask()
      .then((found) => {
        if (!live) return;
        setRead(found);
        setError(null);
      })
      .catch(
        (e: unknown) =>
          live && setError(e instanceof Error ? e.message : String(e)),
      );
    return () => {
      live = false;
    };
  }, [ask]);

  if (error) {
    return (
      <Alert variant="destructive">
        <AlertTitle>Could not read Bigin</AlertTitle>
        <AlertDescription>{error}</AlertDescription>
      </Alert>
    );
  }
  if (!read) {
    return <Skeleton aria-busy="true" className="h-64 w-full rounded-[22px]" />;
  }

  async function readNow(): Promise<void> {
    setReading(true);
    try {
      const found = await ask();
      setRead(found);
      if (found.read_at) toast.success("Read Bigin just now.");
    } catch (e) {
      toast.error(reasonOf(e, "Bigin was not read. Try again in a moment."));
    } finally {
      setReading(false);
    }
  }

  const label = PERIODS.find((p) => p.value === period)!.label;
  return (
    <div className="flex flex-col gap-4">
      {read.problem && (
        <Alert>
          <AlertTitle>{read.problem.title}</AlertTitle>
          <AlertDescription>{read.problem.detail}</AlertDescription>
        </Alert>
      )}
      <div className={`${PANEL} flex flex-col gap-4`}>
        <div className="flex flex-wrap items-center justify-between gap-3">
          <h3 className="sr-only">New deals</h3>
          <Select value={period} onValueChange={setPeriod}>
            <SelectTrigger size="sm" aria-label="Period">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              <SelectGroup>
                {PERIODS.map((p) => (
                  <SelectItem key={p.value} value={p.value}>
                    {p.label}
                  </SelectItem>
                ))}
              </SelectGroup>
            </SelectContent>
          </Select>
          <div className="flex items-center gap-3">
            {read.read_at && (
              <span className="text-[13px] text-muted-foreground">
                Last read {when(read.read_at)}
              </span>
            )}
            <Button
              variant="outline"
              size="sm"
              disabled={reading}
              onClick={() => void readNow()}
            >
              <RefreshCw data-icon="inline-start" aria-hidden="true" />
              Read now
            </Button>
          </div>
        </div>
        {read.read_at && (
          <dl className="flex flex-col gap-0.5 text-[13px]">
            <dt className="text-muted-foreground">New deals</dt>
            <dd className="text-[15px] font-medium tabular-nums">
              {read.new.toLocaleString()}
            </dd>
          </dl>
        )}
        {read.new > 0 && (
          <DealChart
            days={read.days}
            label={`New deals per day, ${label.toLowerCase()}`}
          />
        )}
      </div>
      {read.pipelines.length > 0 && (
        <div className={`${PANEL} flex flex-col gap-4`}>
          <div className="flex flex-col gap-1">
            <h3 className="text-[15px] font-semibold">Pipelines</h3>
            <p className="text-[13px] text-muted-foreground">{label}.</p>
          </div>
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Pipeline</TableHead>
                <TableHead className="text-right">New deals</TableHead>
                <TableHead className="text-right">Updated deals</TableHead>
                <TableHead className="text-right max-sm:hidden">
                  Last change
                </TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {read.pipelines.map((p) => (
                <TableRow key={p.id}>
                  <TableCell className="whitespace-normal">
                    <span className="font-medium">{p.name}</span>
                    {p.sub && (
                      <span className="block text-[13px] text-muted-foreground">
                        {p.sub}
                      </span>
                    )}
                  </TableCell>
                  <TableCell className="text-right tabular-nums">
                    {p.new.toLocaleString()}
                  </TableCell>
                  <TableCell className="text-right tabular-nums">
                    {p.updated.toLocaleString()}
                  </TableCell>
                  <TableCell className="text-right text-muted-foreground tabular-nums max-sm:hidden">
                    {p.changed_at ? when(p.changed_at) : "None"}
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </div>
      )}
    </div>
  );
}
