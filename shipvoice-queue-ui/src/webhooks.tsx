import { useEffect, useState } from "react";
import { Check, Copy } from "lucide-react";
import { Badge, Button, cn } from "@shipvoice/sdk-ui/kit";

interface Hook {
  id: string;
  short: string;
  long: string;
  /** Where others post it, for one the queue receives. */
  path?: string;
  note?: string;
  example: object;
}

const CALL = {
  id: "evt_5c1b0f2e",
  queue: "front-desk",
  call_id: "AJ_Pb5ienRTYkSN",
  room: "call-0134",
  caller: { identity: "sip_+14165550134", name: "John Doe", number: "+14165550134" },
};

const SENT: Hook[] = [
  {
    id: "call.waiting",
    short: "A caller joined the line",
    long: "Every seat is taken, so the caller is on hold. position is their place in line.",
    example: { event: "call.waiting", ...CALL, position: 2, at: "2026-12-28T19:31:00.000+00:00" },
  },
  {
    id: "call.seated",
    short: "A caller got a seat",
    long: "The caller now talks to the AI. waited_s is how long they were on hold.",
    example: { event: "call.seated", ...CALL, waited_s: 42.1, at: "2026-12-28T19:31:42.000+00:00" },
  },
  {
    id: "call.left",
    short: "A caller hung up or finished",
    long: "The call left the queue. reason is hung_up, finished or timed_out.",
    example: {
      event: "call.left",
      ...CALL,
      reason: "hung_up",
      at: "2026-12-28T19:36:10.000+00:00",
    },
  },
  {
    id: "queue.full",
    short: "The line is as long as you allow",
    long: "This caller was not let in: every seat is taken and max_waiting callers already wait.",
    example: {
      event: "queue.full",
      ...CALL,
      seats: 8,
      limit: 10,
      at: "2026-12-28T19:32:00.000+00:00",
    },
  },
];

const RECEIVED: Hook[] = [
  {
    id: "POST /events",
    path: "/events",
    short: "Calls your team has",
    long: "Send call.ringing, call.with_person or call.ended, and the board shows the call with that teammate. It changes what the board shows, never the call.",
    example: {
      event: "call.with_person",
      call_id: CALL.call_id,
      room: CALL.room,
      person: "Kai",
      caller: { name: "John Doe", number: "+14165550134" },
    },
  },
  {
    id: "POST /livekit",
    path: "/livekit",
    short: "LiveKit's own webhook",
    long: "When LiveKit closes a room, its call leaves the board, even if nobody sent call.ended.",
    note: "Paste it in your LiveKit project's settings, under Webhooks.",
    example: { event: "room_finished", room: { name: CALL.room } },
  },
];

export interface QueueWebhooksProps {
  /** The address others reach the queue's server at, for the URLs to paste. */
  serverUrl?: string;
  className?: string;
}

/** The events the queue sends and takes, each with an example. */
export function QueueWebhooks({ serverUrl, className }: QueueWebhooksProps) {
  const [picked, setPicked] = useState(SENT[0]!.id);
  const hook = [...SENT, ...RECEIVED].find((h) => h.id === picked)!;
  const groups = [
    { label: "Sent by the queue", hooks: SENT },
    { label: "Received by the queue", hooks: RECEIVED },
  ];
  return (
    <div className={cn("@container", className)}>
      <div className="grid grid-cols-[minmax(0,1fr)] gap-6 @3xl:grid-cols-[minmax(0,1fr)_minmax(0,24rem)]">
        <div className="flex flex-col gap-2 self-start rounded-[22px] p-2 ring-1 ring-black/[.06]">
          {groups.map(({ label, hooks }) => (
            <div key={label} className="flex flex-col gap-0.5">
              <p className="px-3 pt-2 pb-1 text-[12px] font-medium text-muted-foreground">
                {label}
              </p>
              <ul aria-label={label} className="flex flex-col gap-0.5">
                {hooks.map(({ id, short }) => (
                  <li key={id}>
                    <button
                      type="button"
                      aria-current={id === picked || undefined}
                      onClick={() => setPicked(id)}
                      className={cn(
                        "flex w-full flex-col gap-0.5 rounded-[14px] px-3 py-2.5 text-left transition-colors outline-none hover:bg-muted focus-visible:ring-2 focus-visible:ring-ring/50",
                        id === picked && "bg-muted",
                      )}
                    >
                      <code className="text-[13.5px] font-semibold">{id}</code>
                      <span className="text-[13px] text-muted-foreground">{short}</span>
                    </button>
                  </li>
                ))}
              </ul>
            </div>
          ))}
        </div>
        <Detail key={hook.id} hook={hook} serverUrl={serverUrl} />
      </div>
    </div>
  );
}

function Detail({ hook, serverUrl }: { hook: Hook; serverUrl?: string }) {
  const url = serverUrl && hook.path && serverUrl.replace(/\/+$/, "") + hook.path;
  return (
    <section
      aria-label={`About ${hook.id}`}
      className="flex flex-col gap-4 rounded-[22px] bg-muted p-5 @3xl:sticky @3xl:top-4 @3xl:self-start"
    >
      <div className="flex flex-col gap-3">
        <h3 className="font-mono text-[13px] font-semibold">{hook.id}</h3>
        <p className="text-[14px] leading-relaxed">{hook.long}</p>
      </div>
      {url && (
        <div className="flex flex-col gap-2 border-t border-black/[.08] pt-4">
          <p className="text-[12px] font-medium text-muted-foreground">URL to paste</p>
          <div className="flex items-center gap-2">
            <code className="min-w-0 flex-1 rounded-[10px] bg-background px-3 py-1.5 text-[12.5px] break-all ring-1 ring-black/[.06]">
              {url}
            </code>
            <CopyButton text={url} />
          </div>
          {hook.note && <p className="text-[13px] text-muted-foreground">{hook.note}</p>}
        </div>
      )}
      <div className="flex flex-col gap-2 border-t border-black/[.08] pt-4">
        <p className="text-[12px] font-medium text-muted-foreground">Example</p>
        <pre className="overflow-x-auto rounded-[14px] bg-background p-3 font-mono text-[12px] leading-relaxed ring-1 ring-black/[.06]">
          {JSON.stringify(hook.example, null, 2)}
        </pre>
      </div>
      <p className="border-t border-black/[.08] pt-4 text-[13px] text-muted-foreground">
        {hook.path === "/livekit"
          ? "Signed by LiveKit with your API secret."
          : "X-Shipvoice-Signature is the body's HMAC-SHA256 with your secret, in hex."}
        {!hook.path && " A receiver that fails gets it again after 1, 2 and 4 seconds."}
      </p>
    </section>
  );
}

function CopyButton({ text }: { text: string }) {
  const [said, setSaid] = useState("Copy");
  useEffect(() => {
    if (said !== "Copied") return;
    const timer = setTimeout(() => setSaid("Copy"), 1500);
    return () => clearTimeout(timer);
  }, [said]);
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(text);
      setSaid("Copied");
    } catch {
      setSaid("Select it to copy");
    }
  };
  const Icon = said === "Copied" ? Check : Copy;
  return (
    <Button type="button" variant="outline" size="sm" onClick={copy}>
      <Icon data-icon="inline-start" aria-hidden />
      {said}
    </Button>
  );
}
