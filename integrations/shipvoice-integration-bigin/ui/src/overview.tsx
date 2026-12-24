import { useEffect, useState } from "react";
import { useHostApi } from "@shipvoice/sdk-ui";
import {
  Alert,
  AlertDescription,
  AlertTitle,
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
  /** Deals added in the period; null when Bigin could not be read. */
  new: number | null;
  days: { day: string; deals: number }[];
  /** Each pipeline kept in step, or each part of one split into several. */
  pipelines: {
    id: string;
    name: string;
    sub: string | null;
    new: number;
    updated: number;
  }[];
}

const PANEL = "rounded-[22px] bg-background p-5 ring-1 ring-black/[.06]";
const PERIODS = [
  { value: "7", label: "Last 7 days" },
  { value: "14", label: "Last 14 days" },
  { value: "30", label: "Last 30 days" },
];

/** New deals over a period, for however many pipelines the account has. */
export function OverviewPanel() {
  const api = useHostApi();
  const [period, setPeriod] = useState("7");
  const [read, setRead] = useState<Overview | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let live = true;
    const zone = Intl.DateTimeFormat().resolvedOptions().timeZone;
    api
      .get<Overview>(
        `/overview?days=${period}&zone=${encodeURIComponent(zone)}`,
      )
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
  }, [api, period]);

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

  const label = PERIODS.find((p) => p.value === period)!.label;
  return (
    <div className="flex flex-col gap-4">
      {read.problem && (
        <Alert>
          <AlertTitle>{read.problem.title}</AlertTitle>
          <AlertDescription>{read.problem.detail}</AlertDescription>
        </Alert>
      )}
      {read.new !== null && (
        <div className={`${PANEL} flex flex-col gap-4`}>
          <Select value={period} onValueChange={setPeriod}>
            <SelectTrigger size="sm" aria-label="Period" className="self-start">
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
          <dl className="flex flex-col gap-0.5 text-[13px]">
            <dt className="text-muted-foreground">New deals</dt>
            <dd className="text-[15px] font-medium tabular-nums">
              {read.new.toLocaleString()}
            </dd>
          </dl>
          {read.new > 0 && (
            <DealChart
              days={read.days}
              label={`New deals per day, ${label.toLowerCase()}`}
            />
          )}
          {read.pipelines.length > 0 && (
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Pipeline</TableHead>
                  <TableHead className="text-right">New deals</TableHead>
                  <TableHead className="text-right">Updated deals</TableHead>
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
                    <TableCell className="text-right text-muted-foreground tabular-nums">
                      {p.updated.toLocaleString()}
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          )}
        </div>
      )}
    </div>
  );
}
