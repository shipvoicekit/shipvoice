/** Meta leads a day, drawn as Overview draws its calls. */
import { Area, AreaChart, CartesianGrid, XAxis, YAxis } from "recharts";

import {
  ChartContainer,
  ChartTooltip,
  ChartTooltipContent,
  type ChartConfig,
} from "@shipvoice/sdk-ui/chart";

import type { LeadCounts } from "./host.js";

const LEADS = {
  leads: { label: "Leads", color: "var(--viz-blue)" },
} satisfies ChartConfig;

// A day is already the reader's own, so it is written as it is.
const dayName = (day: string): string =>
  new Date(`${day}T00:00:00Z`).toLocaleDateString(undefined, {
    month: "short",
    day: "numeric",
    timeZone: "UTC",
  });

export function LeadChart({
  days,
  label,
}: {
  days: LeadCounts["days"];
  label: string;
}) {
  return (
    <ChartContainer
      config={LEADS}
      className="aspect-auto h-[180px] w-full"
      role="img"
      aria-label={label}
    >
      <AreaChart
        accessibilityLayer
        data={days.map((d) => ({ ...d, label: dayName(d.day) }))}
        margin={{ top: 8, right: 8, bottom: 0, left: 0 }}
      >
        <defs>
          <linearGradient id="meta-leads" x1="0" y1="0" x2="0" y2="1">
            <stop
              offset="5%"
              stopColor="var(--color-leads)"
              stopOpacity={0.45}
            />
            <stop
              offset="95%"
              stopColor="var(--color-leads)"
              stopOpacity={0.04}
            />
          </linearGradient>
        </defs>
        <CartesianGrid vertical={false} strokeDasharray="3 3" />
        <XAxis
          dataKey="label"
          tickLine={false}
          axisLine={false}
          tickMargin={8}
          minTickGap={24}
        />
        <YAxis
          width={28}
          tickLine={false}
          axisLine={false}
          tickCount={3}
          allowDecimals={false}
        />
        <ChartTooltip
          cursor={false}
          content={<ChartTooltipContent indicator="dot" />}
        />
        <Area
          dataKey="leads"
          type="monotone"
          fill="url(#meta-leads)"
          stroke="var(--color-leads)"
          strokeWidth={2}
          isAnimationActive={false}
        />
      </AreaChart>
    </ChartContainer>
  );
}
