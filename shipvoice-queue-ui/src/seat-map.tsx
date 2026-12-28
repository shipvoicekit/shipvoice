import { useRef } from "react";
import { UserRound } from "lucide-react";
import {
  cn,
  Tooltip,
  TooltipContent,
  TooltipProvider,
  TooltipTrigger,
} from "@shipvoice/sdk-ui/kit";

import { useQueue } from "./context.js";
import { Panel } from "./panel.js";
import { formatWait } from "./time.js";
import type { QueueSnapshot } from "./types.js";

type State = "ai" | "person" | "ringing" | "waiting" | "free";

const LOOK: Record<State, { label: string; color: string }> = {
  ai: { label: "Talking to the AI", color: "var(--viz-blue)" },
  person: { label: "With a teammate", color: "var(--viz-green)" },
  ringing: { label: "Ringing a teammate", color: "var(--viz-purple)" },
  waiting: { label: "Waiting", color: "var(--viz-orange)" },
  free: { label: "Free", color: "transparent" },
};
const ORDER = Object.keys(LOOK) as State[];

interface Taken {
  id: string;
  state: State;
  name?: string;
  number: string;
  line: string;
  since: string;
}

/** Everyone on the line: the callers being talked to, then the ones waiting, in turn. */
function everyone({ active, callers, people }: QueueSnapshot): Taken[] {
  const nameOf = (id: string) => people.find((p) => p.id === id)?.name ?? "a teammate";
  const found: Taken[] = [
    ...active.map((c): Taken => {
      const { id, name, number, since } = c;
      return c.with === "ai"
        ? { id, name, number, since, state: "ai", line: LOOK.ai.label }
        : { id, name, number, since, state: "person", line: `With ${nameOf(c.with.personId)}` };
    }),
    ...callers.map(({ id, name, number, waitingSince: since, position, ringing }): Taken => {
      return ringing
        ? { id, name, number, since, state: "ringing", line: `Ringing ${nameOf(ringing.personId)}` }
        : { id, name, number, since, state: "waiting", line: `Number ${position} in line` };
    }),
  ];
  return found.sort(
    (a, b) =>
      ORDER.indexOf(a.state) - ORDER.indexOf(b.state) || Date.parse(a.since) - Date.parse(b.since),
  );
}

/** Rows of 20 that double before they fill, and halve again once well below that. */
function useRoom(taken: number): number {
  const room = useRef(20);
  while (taken > room.current * 0.75) room.current *= 2;
  while (room.current > 20 && taken < (room.current / 2) * 0.75 - 3) room.current /= 2;
  return room.current;
}

/** Every caller as a figure, coloured by who has them. Point at one to see who it is. */
export function SeatMap({ className }: { className?: string }) {
  const { snapshot, secondsSince } = useQueue();
  const taken = snapshot ? everyone(snapshot) : [];
  const room = useRoom(taken.length);
  if (!snapshot) return null;
  const used = new Set(taken.map((t) => t.state));

  return (
    <Panel
      title="Callers"
      caption="Each figure is one caller."
      aside={`${taken.length} on the line`}
      className={className}
    >
      <TooltipProvider delayDuration={80}>
        <ul
          aria-label="Callers on the line"
          className="grid grid-cols-10 justify-items-center gap-y-1.5 md:grid-cols-20"
        >
          {taken.map((t) => (
            <li key={t.id}>
              <Tooltip>
                <TooltipTrigger asChild>
                  <button
                    type="button"
                    aria-label={`${t.name ?? t.number}, ${t.line}`}
                    className="grid size-9 place-items-center rounded-md outline-none hover:bg-black/[.04] focus-visible:ring-2 focus-visible:ring-ring"
                  >
                    <Figure state={t.state} className="size-6" />
                  </button>
                </TooltipTrigger>
                <TooltipContent
                  side="top"
                  className="flex-col items-start gap-0.5 text-[13px] tabular-nums"
                >
                  <span className="font-medium">{t.name ?? t.number}</span>
                  {t.name && <span className="opacity-70">{t.number}</span>}
                  <span>
                    {t.line} · {formatWait(secondsSince(t.since))}
                  </span>
                </TooltipContent>
              </Tooltip>
            </li>
          ))}
          {Array.from({ length: room - taken.length }, (_, i) => (
            <li key={`free-${i}`} aria-hidden className="grid size-9 place-items-center">
              <Figure state="free" className="size-6" />
            </li>
          ))}
        </ul>
      </TooltipProvider>
      <div className="flex flex-wrap gap-x-4 gap-y-1 text-[13px] text-muted-foreground">
        {ORDER.filter((s) => s !== "free" && (s === "ai" || s === "waiting" || used.has(s))).map(
          (state) => (
            <span key={state} className="flex items-center gap-1.5">
              <Figure state={state} className="size-3.5" />
              {LOOK[state].label}
            </span>
          ),
        )}
      </div>
    </Panel>
  );
}

function Figure({ state, className }: { state: State; className: string }) {
  if (state === "free")
    return (
      <span
        className={cn(className, "rounded-full border border-dashed border-muted-foreground/40")}
      />
    );
  return (
    <UserRound
      aria-hidden
      className={className}
      strokeWidth={1.75}
      style={{ color: LOOK[state].color }}
      fill="currentColor"
      fillOpacity={0.15}
    />
  );
}
