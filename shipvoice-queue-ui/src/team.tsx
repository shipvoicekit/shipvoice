import type { ReactNode } from "react";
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
import { Panel } from "./panel.js";
import { formatWait } from "./time.js";
import type { PersonStatus, Teammate } from "./types.js";

const LOOK = {
  free: { label: "Free", variant: "success" },
  ringing: { label: "Ringing", variant: "secondary" },
  on_call: { label: "On a call", variant: "warning" },
  away: { label: "Away", variant: "outline" },
} as const;
const ORDER = Object.keys(LOOK) as PersonStatus[];

export interface TeamProps {
  /** More about a teammate, under the name. */
  renderPerson?: (person: Teammate) => ReactNode;
  className?: string;
}

/** The teammates calls are handed to, and who each one talks to. */
export function Team({ renderPerson, className }: TeamProps) {
  const { snapshot, secondsSince } = useQueue();
  if (!snapshot) return null;
  const people = [...snapshot.people].sort(
    (a, b) => ORDER.indexOf(a.status) - ORDER.indexOf(b.status) || a.name.localeCompare(b.name),
  );
  const calls = new Map([...snapshot.callers, ...snapshot.active].map((c) => [c.id, c]));

  return (
    <Panel title="Team" caption="Who has a call now." className={className}>
      {people.length === 0 ? (
        <Empty className="border py-8">
          <EmptyHeader>
            <EmptyTitle>No teammate has a call.</EmptyTitle>
            <EmptyDescription>Calls handed to a person show here.</EmptyDescription>
          </EmptyHeader>
        </Empty>
      ) : (
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>Name</TableHead>
              <TableHead>Status</TableHead>
              <TableHead className="text-right">Time</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {people.map((person) => {
              const call = person.callerId ? calls.get(person.callerId) : undefined;
              const { label, variant } = LOOK[person.status];
              return (
                <TableRow key={person.id}>
                  <TableCell className="whitespace-normal">
                    <span className="font-medium">{person.name}</span>
                    {call && (
                      <span className="block text-[13px] text-muted-foreground tabular-nums">
                        {call.name ?? call.number}
                      </span>
                    )}
                    {renderPerson?.(person)}
                  </TableCell>
                  <TableCell>
                    <Badge variant={variant} className="h-5 text-[11.5px]">
                      {label}
                    </Badge>
                  </TableCell>
                  <TableCell className="text-right text-muted-foreground tabular-nums">
                    {person.status === "ringing" || person.status === "on_call"
                      ? formatWait(secondsSince(person.since))
                      : ""}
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
