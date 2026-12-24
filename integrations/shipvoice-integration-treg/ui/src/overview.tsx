import { ago } from "@shipvoice/sdk-ui";
import {
  Chip,
  Button,
  Progress,
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@shipvoice/sdk-ui/kit";

import type { TregState } from "./host.js";
import { USE_LABEL, usd } from "./parts.js";

export function Overview({
  state,
  onCalls,
}: {
  state: TregState;
  onCalls: () => void;
}) {
  const cap = state.settings.daily_cap_usd;
  const share = cap ? Math.min(100, (state.spent_today_usd / cap) * 100) : null;
  return (
    <>
      <div className="grid gap-px overflow-hidden rounded-[18px] bg-black/[.06] ring-1 ring-black/[.06] sm:grid-cols-[1.4fr_1fr_1fr]">
        <div className="flex flex-col gap-1 bg-white p-5">
          <span className="text-[13px] text-muted-foreground">
            Balance on Treg
          </span>
          <span className="text-[28px] font-semibold tracking-[-0.03em] tabular-nums">
            {state.balance_usd === null ? "Not read" : usd(state.balance_usd)}
          </span>
          <span className="text-[13px] text-muted-foreground">
            {state.balance_at
              ? `Read ${ago(state.balance_at)}`
              : "Top it up in Treg's dashboard."}
          </span>
        </div>
        <div className="flex flex-col gap-1 bg-white p-5">
          <span className="text-[13px] text-muted-foreground">Spent today</span>
          <span className="text-[20px] font-semibold tabular-nums">
            {usd(state.spent_today_usd)}
          </span>
          {share !== null && cap !== null && (
            <div className="mt-1 flex flex-col gap-1.5">
              <Progress
                value={share}
                aria-label="Today against the daily cap"
              />
              <span className="text-[13px] text-muted-foreground">
                of {usd(cap)} a day
              </span>
            </div>
          )}
        </div>
        <div className="flex flex-col gap-1 bg-white p-5">
          <span className="text-[13px] text-muted-foreground">This month</span>
          <span className="text-[20px] font-semibold tabular-nums">
            {usd(state.spent_month_usd)}
          </span>
        </div>
      </div>

      <div className="overflow-hidden rounded-[18px] ring-1 ring-black/[.06]">
        <Table aria-label="Spend by use">
          <TableHeader>
            <TableRow className="hover:bg-transparent">
              <TableHead className="pl-5">Use</TableHead>
              <TableHead className="text-right">Calls today</TableHead>
              <TableHead className="text-right">Today</TableHead>
              <TableHead className="pr-5 text-right">This month</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {state.by_use.map((u) => (
              <TableRow key={u.use} className="h-14">
                <TableCell className="pl-5">
                  <span className="font-medium">{USE_LABEL[u.use]}</span>
                  {!state.settings.uses[u.use] && (
                    <Chip variant="caption" color="soft" className="ml-2">
                      Off
                    </Chip>
                  )}
                </TableCell>
                <TableCell className="text-right tabular-nums">
                  {u.calls}
                </TableCell>
                <TableCell className="text-right tabular-nums">
                  {usd(u.today_usd)}
                </TableCell>
                <TableCell className="pr-5 text-right tabular-nums">
                  {usd(u.month_usd)}
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </div>
      <div>
        <Button variant="outline" size="sm" onClick={onCalls}>
          See every call
        </Button>
      </div>
    </>
  );
}
