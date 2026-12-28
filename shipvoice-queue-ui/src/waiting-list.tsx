import type { ReactNode } from "react";
import {
  cn,
  Empty,
  EmptyDescription,
  EmptyHeader,
  EmptyTitle,
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@shipvoice/sdk-ui/kit";

import { useQueue } from "./context.js";
import { Panel } from "./panel.js";
import { formatWait } from "./time.js";
import type { WaitingCaller } from "./types.js";

export interface WaitingListProps {
  /** Seconds after which a wait shows in amber. Default 60. */
  warnAfter?: number;
  /** Seconds after which a wait shows in red. Default 180. */
  alertAfter?: number;
  /** More about a caller, under the name: a link to your CRM, a note. */
  renderCaller?: (caller: WaitingCaller) => ReactNode;
  className?: string;
}

/** Who waits, for whom, and for how long. */
export function WaitingList({
  warnAfter = 60,
  alertAfter = 180,
  renderCaller,
  className,
}: WaitingListProps) {
  const { snapshot, secondsSince } = useQueue();
  if (!snapshot) return null;
  const callers = [...snapshot.callers].sort(
    (a, b) => Date.parse(a.waitingSince) - Date.parse(b.waitingSince),
  );
  const nameOf = (id: string) => snapshot.people.find((p) => p.id === id)?.name ?? "a teammate";

  return (
    <Panel title="Waiting" caption="Oldest first." className={className}>
      {callers.length === 0 ? (
        <Empty className="border py-8">
          <EmptyHeader>
            <EmptyTitle>No one is waiting.</EmptyTitle>
            <EmptyDescription>A caller shows here when every seat is taken.</EmptyDescription>
          </EmptyHeader>
        </Empty>
      ) : (
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead className="w-10">#</TableHead>
              <TableHead>Caller</TableHead>
              <TableHead>Waiting for</TableHead>
              <TableHead className="text-right">Time</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {callers.map((caller, i) => {
              const wait = secondsSince(caller.waitingSince);
              return (
                <TableRow key={caller.id}>
                  <TableCell className="text-muted-foreground tabular-nums">{i + 1}</TableCell>
                  <TableCell className="whitespace-normal">
                    <span className="font-medium tabular-nums">{caller.name ?? caller.number}</span>
                    {caller.name && (
                      <span className="block text-[13px] text-muted-foreground tabular-nums">
                        {caller.number}
                      </span>
                    )}
                    {renderCaller?.(caller)}
                  </TableCell>
                  <TableCell>
                    {caller.ringing
                      ? nameOf(caller.ringing.personId)
                      : caller.stage === "ai"
                        ? "The AI"
                        : "A teammate"}
                  </TableCell>
                  <TableCell
                    className={cn(
                      "text-right tabular-nums",
                      wait >= alertAfter ? "text-destructive" : wait >= warnAfter && "text-warning",
                    )}
                  >
                    {formatWait(wait)}
                  </TableCell>
                </TableRow>
              );
            })}
          </TableBody>
        </Table>
      )}
    </Panel>
  );
}
