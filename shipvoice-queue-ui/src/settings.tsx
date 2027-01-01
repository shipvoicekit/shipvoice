import type { ReactNode } from "react";
import { Badge } from "@shipvoice/sdk-ui/kit";

import { useQueue } from "./context.js";
import { formatToday } from "./hours.js";
import { Panel } from "./panel.js";

const minutes = (s: number) =>
  s < 60 ? `${s} seconds` : `${Math.round(s / 6) / 10} minute${s === 60 ? "" : "s"}`;

/** What the server runs with, and where each value is set. Nothing here can be changed. */
export function QueueSettings({ className }: { className?: string }) {
  const { snapshot } = useQueue();
  const settings = snapshot?.settings;
  if (!snapshot || !settings) return null;
  return (
    <div className={className ?? "flex flex-col gap-4"}>
      <Panel title="Queue" caption="Set where you make the Queue, in your agent's code.">
        <dl className="flex flex-col divide-y divide-black/[.06]">
          <Row name="AI seats" set="seats">
            {snapshot.seats.max} calls at once
          </Row>
          {settings.maxWaiting !== undefined && (
            <Row name="Longest line" set="max_waiting">
              {settings.maxWaiting === null ? "No limit" : `${settings.maxWaiting} callers`}
            </Row>
          )}
          {settings.maxWaitSeconds !== undefined && (
            <Row name="Longest wait" set="max_wait">
              {settings.maxWaitSeconds === null ? "No limit" : minutes(settings.maxWaitSeconds)}
            </Row>
          )}
          {settings.callbackAfterSeconds !== undefined && (
            <Row name="Offer a callback after" set="offer_callback_after">
              {settings.callbackAfterSeconds === null
                ? "No callbacks"
                : minutes(settings.callbackAfterSeconds)}
            </Row>
          )}
          {snapshot.hours && (
            <Row name="Hours today" set="hours">
              {formatToday(snapshot.hours)}, {snapshot.hours.timeZone}
            </Row>
          )}
        </dl>
      </Panel>
      <Panel title="Webhooks" caption="As set in the environment of the server this page reads.">
        <dl className="flex flex-col divide-y divide-black/[.06]">
          <Row name="Send events to" set="SHIPVOICE_QUEUE_WEBHOOK_URL">
            {settings.webhookHost ?? <NotSet />}
          </Row>
          <Row name="Signing secret" set="SHIPVOICE_QUEUE_WEBHOOK_SECRET">
            {settings.secretSet ? <IsSet /> : <NotSet />}
          </Row>
          <Row name="LiveKit's webhook" set="LIVEKIT_API_KEY, LIVEKIT_API_SECRET">
            {settings.livekitReady ? <IsSet /> : <NotSet />}
          </Row>
        </dl>
      </Panel>
    </div>
  );
}

function Row({ name, set, children }: { name: string; set: string; children: ReactNode }) {
  return (
    <div className="flex flex-wrap items-center justify-between gap-x-6 gap-y-1 py-3 first:pt-0 last:pb-0">
      <dt className="flex min-w-0 flex-col gap-0.5">
        <span className="text-[14px] font-medium">{name}</span>
        <code className="text-[12.5px] break-words text-muted-foreground">{set}</code>
      </dt>
      <dd className="text-[14px] tabular-nums">{children}</dd>
    </div>
  );
}

const IsSet = () => (
  <Badge variant="success" className="h-5 text-[11.5px]">
    Set
  </Badge>
);
const NotSet = () => (
  <Badge variant="outline" className="h-5 text-[11.5px]">
    Not set
  </Badge>
);
