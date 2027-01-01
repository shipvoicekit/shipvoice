import { useState } from "react";
import {
  Badge,
  Select,
  SelectContent,
  SelectGroup,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@shipvoice/sdk-ui/kit";

import { useQueue } from "./context.js";
import { chartPoints, QueueChart } from "./chart.js";
import { formatChange, formatToday } from "./hours.js";
import { Panel } from "./panel.js";
import { formatClock } from "./time.js";

const PERIODS = [
  { value: "hour", label: "Last hour", minutes: 60 },
  { value: "day", label: "Last 24 hours", minutes: 24 * 60 },
];

/** How many wait, how many seats are in use, and both over time. */
export function QueueOverview({ className }: { className?: string }) {
  const { snapshot } = useQueue();
  const [picked, setPicked] = useState("hour");
  if (!snapshot) return null;
  const { seats, callers, history, now, hours, callbacks } = snapshot;
  const period = PERIODS.find((p) => p.value === picked)!;
  const points = chartPoints(history, Date.parse(now) - period.minutes * 60_000);

  return (
    <Panel className={className}>
      <div className="flex flex-wrap items-center justify-between gap-3">
        <Select value={picked} onValueChange={setPicked}>
          <SelectTrigger size="sm" aria-label="Period">
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            <SelectGroup>
              {PERIODS.map(({ value, label }) => (
                <SelectItem key={value} value={value}>
                  {label}
                </SelectItem>
              ))}
            </SelectGroup>
          </SelectContent>
        </Select>
        <span className="text-[13px] text-muted-foreground">Updated {formatClock(now)}</span>
      </div>
      <dl className="flex flex-wrap gap-x-8 gap-y-2 text-[13px]">
        <Figure name="Waiting now" value={callers.length} />
        <Figure name="Seats in use" value={`${seats.inUse} of ${seats.max}`} />
        {callbacks && <Figure name="Callbacks booked" value={callbacks.length} />}
        {hours && (
          <div className="flex flex-col gap-0.5">
            <dt className="text-muted-foreground">Hours today</dt>
            <dd className="flex flex-wrap items-center gap-2 text-[15px] font-medium tabular-nums">
              <Badge variant={hours.open ? "success" : "outline"} className="h-5 text-[11.5px]">
                {hours.open ? "Open" : "Closed"}
              </Badge>
              {formatToday(hours)}
              {hours.nextChange && (
                <span className="text-[13px] font-normal text-muted-foreground">
                  {hours.open ? "Closes" : "Opens"}{" "}
                  {formatChange(hours.nextChange, now, hours.timeZone)}
                </span>
              )}
            </dd>
          </div>
        )}
      </dl>
      {points.length > 1 ? (
        <QueueChart
          points={points}
          seats={seats.max}
          label={`Seats in use and callers waiting, ${period.label.toLowerCase()}`}
        />
      ) : (
        <p className="text-[13px] text-muted-foreground">The chart starts in a minute.</p>
      )}
    </Panel>
  );
}

function Figure({ name, value }: { name: string; value: string | number }) {
  return (
    <div className="flex flex-col gap-0.5">
      <dt className="text-muted-foreground">{name}</dt>
      <dd className="text-[15px] font-medium tabular-nums">{value}</dd>
    </div>
  );
}
