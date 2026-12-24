/**
 * Record every call on a Twilio trunk (the founder, 2026-12-05).
 *
 * Twilio records a SIP trunk as a whole: every call on every number on it,
 * from answer, or none. So the switch sits on the trunk's own row, names its
 * scope ("Record every call"), and lists the numbers it covers with the agent
 * on each. No agent has a Twilio switch of its own. When an agent on the trunk
 * has Record calls off, the row says so before and after the switch goes on,
 * and the confirm dialog says it again. Turning it on is the Admin's alone:
 * Twilio bills each recording to the client's account.
 */
import { AlertTriangle, Disc } from "lucide-react";
import { useEffect, useState } from "react";

import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
  IconTile,
  Segments,
  Switch,
  ToggleGroupItem,
} from "@shipvoice/sdk-ui/kit";
import { useCanChange } from "@shipvoice/sdk-ui";

import type { Trunk, TrunkMode } from "./host.js";
import { formatPhone, PANEL, useTwilio } from "./parts.js";

function records(trunk: Trunk): boolean {
  return trunk.mode !== "do-not-record";
}

/** The agents on the trunk whose Record calls is off, by name. */
function notRecording(trunk: Trunk): string[] {
  return [
    ...new Set(
      trunk.numbers
        .filter((n) => n.agent_records === false)
        .map((n) => n.agent_name ?? formatPhone(n.number)),
    ),
  ];
}

function listed(names: string[]): string {
  if (names.length < 2) return names[0] ?? "";
  return `${names.slice(0, -1).join(", ")} and ${names[names.length - 1]}`;
}

function TrunkRow({
  trunk,
  canChange,
  onMode,
}: {
  trunk: Trunk;
  canChange: boolean;
  onMode: (mode: TrunkMode) => Promise<void>;
}) {
  const [asking, setAsking] = useState(false);
  const [busy, setBusy] = useState(false);
  const on = records(trunk);
  const count = trunk.numbers.length;
  const off = notRecording(trunk);

  async function change(mode: TrunkMode): Promise<void> {
    setBusy(true);
    try {
      await onMode(mode);
    } finally {
      setBusy(false);
    }
  }

  return (
    <section
      aria-label={`Trunk ${trunk.name}`}
      className={`${PANEL} flex flex-col gap-4`}
    >
      <div className="flex flex-wrap items-start gap-3">
        <IconTile
          variant="soft"
          size="sm"
          className={
            on
              ? "flex-none text-destructive"
              : "flex-none text-muted-foreground"
          }
        >
          <Disc aria-hidden="true" />
        </IconTile>
        <div className="flex min-w-0 flex-1 flex-col gap-0.5">
          <span className="text-[14px] font-medium">Trunk {trunk.name}</span>
          <span className="text-[13px] text-muted-foreground">
            {on
              ? `Twilio records every call on ${count === 1 ? "this number" : `these ${count} numbers`}.`
              : `Twilio can record every call on ${count === 1 ? "this number" : `these ${count} numbers`}, or none.`}{" "}
            It cannot record one call and skip another.
          </span>
        </div>
        <label className="flex items-center gap-2 text-[13px] text-muted-foreground">
          Record every call
          <Switch
            aria-label={`Record every call on ${trunk.name}`}
            checked={on}
            disabled={!canChange || busy}
            onCheckedChange={(next) =>
              next ? setAsking(true) : void change("do-not-record")
            }
          />
        </label>
      </div>

      {on && (
        <div className="flex flex-wrap items-center gap-2 pl-11">
          <span className="text-[12.5px] text-muted-foreground">Channels</span>
          <Segments
            type="single"
            aria-label="Recording channels"
            value={trunk.mode}
            disabled={!canChange || busy}
            onValueChange={(v) => v && void change(v as TrunkMode)}
          >
            <ToggleGroupItem value="record-from-answer">Mixed</ToggleGroupItem>
            <ToggleGroupItem value="dual-record-from-answer">
              Each side apart
            </ToggleGroupItem>
          </Segments>
        </div>
      )}

      <ul
        aria-label={`Numbers on ${trunk.name}`}
        className="flex flex-wrap gap-1.5 pl-11"
      >
        {trunk.numbers.map((n) => (
          <li
            key={n.number}
            className="rounded-lg px-2 py-0.5 text-[12.5px] tabular-nums ring-1 ring-black/[.08]"
          >
            {formatPhone(n.number)}
            <span className="text-muted-foreground">
              {" "}
              · {n.agent_name ?? "No agent"}
            </span>
          </li>
        ))}
      </ul>

      {off.length > 0 && (
        <p className="flex items-start gap-2 pl-11 text-[13px] text-warning">
          <AlertTriangle
            aria-hidden="true"
            className="mt-0.5 size-3.5 flex-none"
          />
          <span>
            {listed(off)} {off.length === 1 ? "has" : "have"} Record calls off.
            {on
              ? " Twilio still records those calls, so the agent tells callers they are recorded."
              : " Turning this on records those calls too."}
          </span>
        </p>
      )}

      {!canChange && (
        <p className="pl-11 text-[12.5px] text-muted-foreground">
          Only the Admin turns this on or off: Twilio bills each recording to
          this account.
        </p>
      )}

      <AlertDialog open={asking} onOpenChange={setAsking}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>
              Record every call on {trunk.name}?
            </AlertDialogTitle>
            <AlertDialogDescription>
              Twilio records every call to{" "}
              {count === 1 ? "this number" : `these ${count} numbers`} from
              answer, and bills each recording to this Twilio account. It cannot
              skip a call.
              {off.length > 0 &&
                ` ${listed(off)} ${off.length === 1 ? "has" : "have"} Record calls off; those calls are recorded too.`}{" "}
              The agents on these numbers will tell callers the call is
              recorded.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Cancel</AlertDialogCancel>
            <AlertDialogAction
              onClick={() => void change("record-from-answer")}
            >
              Record every call
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </section>
  );
}

/** Each trunk the account's numbers point at, above the numbers table. */
export function TrunkRecording() {
  const { account, twilio } = useTwilio();
  const canChange = useCanChange();
  const [trunks, setTrunks] = useState<Trunk[] | null>(null);
  const [problem, setProblem] = useState<string | null>(null);

  useEffect(() => {
    let live = true;
    twilio
      .trunks(account)
      .then((found) => live && setTrunks(found))
      .catch(() => live && setTrunks([]));
    return () => {
      live = false;
    };
  }, [twilio, account]);

  async function setMode(trunk: string, mode: TrunkMode): Promise<void> {
    setProblem(null);
    try {
      setTrunks(await twilio.setRecording(account, trunk, mode));
    } catch {
      setProblem("Twilio did not change the recording. Try again in a moment.");
    }
  }

  if (!trunks?.length) return null;
  return (
    <div className="flex flex-col gap-3">
      {trunks.map((t) => (
        <TrunkRow
          key={t.sid}
          trunk={t}
          canChange={canChange}
          onMode={(mode) => setMode(t.sid, mode)}
        />
      ))}
      {problem && (
        <p role="alert" className="text-[13px] text-destructive">
          {problem}
        </p>
      )}
    </div>
  );
}
