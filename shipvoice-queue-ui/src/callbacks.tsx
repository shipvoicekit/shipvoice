import {
  Badge,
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
import { formatChange, lastDigits } from "./hours.js";
import { Panel } from "./panel.js";
import { formatWait } from "./time.js";

/** Who asked to be called back, in the order they will be, and what each waits for. */
export function Callbacks({ className }: { className?: string }) {
  const { snapshot, secondsSince } = useQueue();
  if (!snapshot?.callbacks) return null;
  const { callbacks, hours, now } = snapshot;
  const closed = hours ? !hours.open : false;
  const opens =
    closed && hours?.nextChange ? formatChange(hours.nextChange, now, hours.timeZone) : null;
  const order = [...callbacks].sort(
    (a, b) => Date.parse(a.waitingSince) - Date.parse(b.waitingSince),
  );

  return (
    <Panel
      title="Callbacks"
      caption={
        closed
          ? `Closed now. These ring when the queue opens${opens ? `, ${opens}` : ""}.`
          : "Each keeps the caller's place in line and rings when a seat frees up."
      }
      aside={`${callbacks.length} booked`}
      className={className}
    >
      {order.length === 0 ? (
        <Empty className="border py-8">
          <EmptyHeader>
            <EmptyTitle>No callbacks booked.</EmptyTitle>
            <EmptyDescription>A caller who presses 1 for a callback shows here.</EmptyDescription>
          </EmptyHeader>
        </Empty>
      ) : (
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead className="w-10">#</TableHead>
              <TableHead>Caller</TableHead>
              <TableHead>Rings</TableHead>
              <TableHead>Status</TableHead>
              <TableHead className="text-right">Waiting</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {order.map((b, i) => (
              <TableRow key={b.id}>
                <TableCell className="text-muted-foreground tabular-nums">{i + 1}</TableCell>
                <TableCell className="font-medium">{b.name ?? "Caller"}</TableCell>
                <TableCell
                  className="tabular-nums"
                  aria-label={`Number ending ${b.number.slice(-3)}`}
                >
                  {lastDigits(b.number)}
                </TableCell>
                <TableCell>
                  {b.state === "dialing" ? (
                    <Badge variant="success" className="h-5 text-[11.5px]">
                      Ringing now
                    </Badge>
                  ) : closed ? (
                    <Badge variant="outline" className="h-5 text-[11.5px]">
                      {opens ? `At opening, ${opens}` : "At opening"}
                    </Badge>
                  ) : (
                    <span className="text-[13px] text-muted-foreground">
                      Next free seat{b.tries > 0 ? `, try ${b.tries + 1}` : ""}
                    </span>
                  )}
                </TableCell>
                <TableCell className="text-right tabular-nums">
                  {formatWait(secondsSince(b.waitingSince))}
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      )}
    </Panel>
  );
}
