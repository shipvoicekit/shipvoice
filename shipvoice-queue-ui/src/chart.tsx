import { useId } from "react";
import { Area, AreaChart, CartesianGrid, ReferenceLine, XAxis, YAxis } from "recharts";
import {
  ChartContainer,
  ChartTooltip,
  ChartTooltipContent,
  type ChartConfig,
} from "@shipvoice/sdk-ui/chart";

import { formatClock } from "./time.js";
import type { HistoryPoint } from "./types.js";

const CONFIG = {
  inUse: { label: "Seats in use", color: "var(--viz-blue)" },
  waiting: { label: "Waiting", color: "var(--viz-orange)" },
} satisfies ChartConfig;

const STEPS_MIN = [1, 2, 5, 10, 30, 60];
const MOST_POINTS = 48;

export interface ChartPoint {
  label: string;
  inUse: number;
  waiting: number;
}

/** The history since `from`, averaged over the finest even step that still reads as a line. */
export function chartPoints(history: readonly HistoryPoint[], from: number): ChartPoint[] {
  const shown = history.filter((h) => Date.parse(h.at) >= from);
  const first = shown[0];
  const last = shown.at(-1);
  if (!first || !last) return [];
  const minutes = (Date.parse(last.at) - Date.parse(first.at)) / 60_000;
  const step = (STEPS_MIN.find((s) => minutes / s <= MOST_POINTS) ?? 60) * 60_000;
  const buckets = new Map<number, HistoryPoint[]>();
  for (const point of shown) {
    const start = Math.floor(Date.parse(point.at) / step) * step;
    const bucket = buckets.get(start);
    if (bucket) bucket.push(point);
    else buckets.set(start, [point]);
  }
  const mean = (values: number[]) =>
    Math.round((values.reduce((a, b) => a + b, 0) / values.length) * 10) / 10;
  return [...buckets].map(([start, points]) => ({
    label: formatClock(start),
    inUse: mean(points.map((p) => p.inUse)),
    waiting: mean(points.map((p) => p.waiting)),
  }));
}

export interface QueueChartProps {
  points: ChartPoint[];
  /** Draws the line callers start to wait at. */
  seats?: number;
  /** What the chart shows, for a screen reader. */
  label: string;
}

/** Seats in use, with the callers waiting stacked on top. */
export function QueueChart({ points, seats, label }: QueueChartProps) {
  const id = useId();
  return (
    <div className="flex flex-col gap-2">
      <ChartContainer
        config={CONFIG}
        className="aspect-auto h-[180px] w-full"
        role="img"
        aria-label={label}
      >
        <AreaChart
          accessibilityLayer
          data={points}
          margin={{ top: 8, right: 8, bottom: 0, left: 0 }}
        >
          <defs>
            <linearGradient id={id} x1="0" y1="0" x2="0" y2="1">
              <stop offset="5%" stopColor="var(--color-inUse)" stopOpacity={0.45} />
              <stop offset="95%" stopColor="var(--color-inUse)" stopOpacity={0.04} />
            </linearGradient>
          </defs>
          <CartesianGrid vertical={false} strokeDasharray="3 3" />
          <XAxis dataKey="label" tickLine={false} axisLine={false} tickMargin={8} minTickGap={24} />
          <YAxis
            width={28}
            tickLine={false}
            axisLine={false}
            tickCount={3}
            allowDecimals={false}
            // Even, so the tick in the middle is a whole number of calls.
            domain={[0, (most: number) => Math.ceil(Math.max(most, seats ?? 0, 1) / 2) * 2]}
          />
          <ChartTooltip cursor={false} content={<ChartTooltipContent indicator="dot" />} />
          <Area
            dataKey="inUse"
            stackId="calls"
            type="monotone"
            fill={`url(#${id})`}
            stroke="var(--color-inUse)"
            strokeWidth={2}
            isAnimationActive={false}
          />
          {/* No line of its own: where no one waits it would hide the blue one. */}
          <Area
            dataKey="waiting"
            stackId="calls"
            type="monotone"
            fill="var(--color-waiting)"
            fillOpacity={0.35}
            stroke="none"
            isAnimationActive={false}
          />
          {seats != null && (
            <ReferenceLine
              y={seats}
              stroke="var(--muted-foreground)"
              strokeDasharray="4 4"
              strokeOpacity={0.7}
              label={{
                value: "Seats",
                position: "insideTopRight",
                fill: "var(--muted-foreground)",
                fontSize: 12,
              }}
            />
          )}
        </AreaChart>
      </ChartContainer>
      <div className="flex gap-4 text-[13px] text-muted-foreground">
        {Object.values(CONFIG).map(({ label, color }) => (
          <span key={label} className="flex items-center gap-1.5">
            <span className="size-2.5 rounded-full" style={{ background: color }} />
            {label}
          </span>
        ))}
      </div>
    </div>
  );
}
