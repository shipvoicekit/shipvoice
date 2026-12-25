/** Appointments booked a day, by agents and by everyone else. */
import { Area, AreaChart, CartesianGrid, XAxis, YAxis } from "recharts";

import {
  ChartContainer,
  ChartTooltip,
  ChartTooltipContent,
  type ChartConfig,
} from "@shipvoice/sdk-ui/chart";

import type { Bookings } from "./host.js";

export const BOOKED = {
  agents: { label: "Booked by agents", color: "var(--viz-blue)" },
  others: { label: "Booked on Setmore", color: "var(--viz-orange)" },
} satisfies ChartConfig;

// A day is already the reader's own, so it is written as it is.
const dayName = (day: string): string =>
  new Date(`${day}T00:00:00Z`).toLocaleDateString(undefined, {
    month: "short",
    day: "numeric",
    timeZone: "UTC",
  });

export function BookingChart({
  days,
  label,
}: {
  days: Bookings["days"];
  label: string;
}) {
  return (
    <ChartContainer
      config={BOOKED}
      className="aspect-auto h-[180px] w-full"
      role="img"
      aria-label={label}
    >
      <AreaChart
        accessibilityLayer
        data={days.map((d) => ({ ...d, label: dayName(d.day) }))}
        margin={{ top: 8, right: 8, bottom: 0, left: 0 }}
      >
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
        {(["agents", "others"] as const).map((key) => (
          <Area
            key={key}
            dataKey={key}
            type="monotone"
            fill={`var(--color-${key})`}
            fillOpacity={key === "agents" ? 0.12 : 0}
            stroke={`var(--color-${key})`}
            strokeWidth={2}
            isAnimationActive={false}
          />
        ))}
      </AreaChart>
    </ChartContainer>
  );
}
