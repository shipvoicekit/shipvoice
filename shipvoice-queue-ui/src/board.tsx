import { Alert, AlertDescription, cn } from "@shipvoice/sdk-ui/kit";

import { Callbacks } from "./callbacks.js";
import { useQueue } from "./context.js";
import { QueueOverview } from "./overview.js";
import { SeatMap } from "./seat-map.js";
import { Team, type TeamProps } from "./team.js";
import { WaitingList, type WaitingListProps } from "./waiting-list.js";

export interface QueueBoardProps {
  renderCaller?: WaitingListProps["renderCaller"];
  renderPerson?: TeamProps["renderPerson"];
  className?: string;
}

/** The live part in one block: the chart, the callers, who waits, the callbacks, and the team. */
export function QueueBoard({ renderCaller, renderPerson, className }: QueueBoardProps) {
  const { snapshot, error } = useQueue();
  return (
    <div className={cn("flex flex-col gap-4", className)}>
      {error && (
        <Alert variant="destructive">
          <AlertDescription>
            Can&apos;t reach the queue. {error.message}
            {snapshot && " This is the last we heard."}
          </AlertDescription>
        </Alert>
      )}
      {!snapshot && !error && (
        <p role="status" className="text-[13px] text-muted-foreground">
          Loading the queue.
        </p>
      )}
      <QueueOverview />
      <SeatMap />
      <WaitingList renderCaller={renderCaller} />
      <Callbacks />
      <Team renderPerson={renderPerson} />
    </div>
  );
}
