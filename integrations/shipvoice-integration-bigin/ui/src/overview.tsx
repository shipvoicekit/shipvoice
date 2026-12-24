import { useEffect, useState } from "react";
import { Bar, BarChart, LabelList, XAxis, YAxis } from "recharts";
import { useHostApi } from "@shipvoice/sdk-ui";
import { ChartContainer, type ChartConfig } from "@shipvoice/sdk-ui/chart";
import {
  Alert,
  AlertDescription,
  AlertTitle,
  Card,
  CardContent,
  Select,
  SelectContent,
  SelectGroup,
  SelectItem,
  SelectTrigger,
  SelectValue,
  Skeleton,
} from "@shipvoice/sdk-ui/kit";

/** What the Python half's '/overview' route answers, read from Bigin live. */
export interface Overview {
  /** What needs attention, in plain words; null when all is well. */
  problem: { title: string; detail: string } | null;
  /** Each board kept in step, its stages in Bigin's order. */
  boards: {
    id: string;
    name: string;
    stages: { name: string; deals: number }[];
  }[];
}

const DEALS = {
  deals: { label: "Deals", color: "var(--viz-blue)" },
} satisfies ChartConfig;

/** The deals at each stage of a pipeline, and a line when something is wrong. */
export function OverviewPanel() {
  const api = useHostApi();
  const [read, setRead] = useState<Overview | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [picked, setPicked] = useState<string | null>(null);

  useEffect(() => {
    let live = true;
    api.get<Overview>("/overview").then(
      (found) => live && setRead(found),
      (e: unknown) =>
        live && setError(e instanceof Error ? e.message : String(e)),
    );
    return () => {
      live = false;
    };
  }, [api]);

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

  const board = read.boards.find((b) => b.id === picked) ?? read.boards[0];
  const total = board?.stages.reduce((sum, s) => sum + s.deals, 0) ?? 0;
  return (
    <div className="flex flex-col gap-4">
      {read.problem && (
        <Alert>
          <AlertTitle>{read.problem.title}</AlertTitle>
          <AlertDescription>{read.problem.detail}</AlertDescription>
        </Alert>
      )}
      {board && (
        <Card>
          <CardContent className="flex flex-col gap-4">
            <div className="flex flex-wrap items-start justify-between gap-3">
              <dl className="flex flex-col gap-0.5 text-[13px]">
                <dt className="text-muted-foreground">Deals</dt>
                <dd className="text-[15px] font-medium tabular-nums">
                  {total.toLocaleString()}
                </dd>
              </dl>
              {read.boards.length > 1 ? (
                <Select value={board.id} onValueChange={setPicked}>
                  <SelectTrigger size="sm" aria-label="Pipeline">
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent align="end">
                    <SelectGroup>
                      {read.boards.map((b) => (
                        <SelectItem key={b.id} value={b.id}>
                          {b.name}
                        </SelectItem>
                      ))}
                    </SelectGroup>
                  </SelectContent>
                </Select>
              ) : (
                <span className="text-[13px] text-muted-foreground">
                  {board.name}
                </span>
              )}
            </div>
            <ChartContainer
              config={DEALS}
              className="aspect-auto w-full"
              style={{ height: board.stages.length * 40 }}
              role="img"
              aria-label={board.stages
                .map((s) => `${s.name}: ${s.deals}`)
                .join(", ")}
            >
              <BarChart
                accessibilityLayer
                layout="vertical"
                data={board.stages}
                margin={{ top: 0, right: 32, bottom: 0, left: 0 }}
              >
                <XAxis type="number" hide domain={[0, "dataMax"]} />
                <YAxis
                  dataKey="name"
                  type="category"
                  width={120}
                  tickLine={false}
                  axisLine={false}
                />
                <Bar
                  dataKey="deals"
                  fill="var(--color-deals)"
                  radius={4}
                  barSize={18}
                  isAnimationActive={false}
                >
                  <LabelList
                    dataKey="deals"
                    position="right"
                    className="fill-foreground"
                  />
                </Bar>
              </BarChart>
            </ChartContainer>
          </CardContent>
        </Card>
      )}
    </div>
  );
}
