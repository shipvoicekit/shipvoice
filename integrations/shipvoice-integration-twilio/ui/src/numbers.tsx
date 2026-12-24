/**
 * Phone numbers: what each number of the account carries, where calls go
 * today, the monthly price, and what texts still need. A table on a wide
 * pane, a list on a narrow one. Read from Twilio each time the tab opens.
 */
import {
  Chip,
  Skeleton,
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from "@shipvoice/sdk-ui/kit";
import { CircleAlert } from "lucide-react";
import { useEffect, useState } from "react";

import type { PhoneNumber } from "./host.js";
import {
  Capabilities,
  formatPhone,
  monthly,
  NUMBER_TYPE,
  PANEL,
  price,
  smsWarning,
  useTwilio,
} from "./parts.js";
import { TrunkRecording } from "./trunks.js";

const POINTS: Record<string, string> = {
  agent: "This install's agent",
  sip: "A SIP trunk elsewhere",
  webhook: "A webhook elsewhere",
  none: "Nothing",
};

const COLUMNS = [
  { label: "Number", width: 200 },
  { label: "Type", width: 110 },
  { label: "Can carry", width: 280 },
  { label: "Calls go to", width: 220 },
  { label: "Monthly", width: 110 },
];

// Every cell starts on the row's first text line, so a number with a label
// and a capability with a note keep their first lines level with the rest.
const CELL = "px-3 py-2 align-top whitespace-normal";

/** Three rows the shape of a number's, while the carrier answers. */
function NumbersSkeleton() {
  return (
    <ul
      aria-busy="true"
      aria-label="Loading numbers"
      className="flex flex-col divide-y divide-border rounded-[22px] ring-1 ring-black/[.06]"
    >
      {[0, 1, 2].map((i) => (
        <li key={i} className="flex items-center gap-4 px-4 py-3.5">
          <span className="flex flex-1 flex-col gap-1.5">
            <Skeleton className="rounded-md h-4 w-36" />
            <Skeleton className="rounded-md h-3 w-24" />
          </span>
          <Skeleton className="h-5 w-28 rounded-md" />
          <Skeleton className="rounded-md hidden h-4 w-24 sm:block" />
        </li>
      ))}
    </ul>
  );
}

function Row({ number: n }: { number: PhoneNumber }) {
  const warning = smsWarning(n);
  return (
    <TableRow className="border-0 hover:bg-muted/40 [&:not(:last-child)>td]:border-b">
      <TableCell className={CELL}>
        <span className="flex flex-col gap-0.5">
          <span className="font-medium tabular-nums">
            {formatPhone(n.number)}
          </span>
          {n.label && (
            <span className="text-[12px] text-muted-foreground">{n.label}</span>
          )}
        </span>
      </TableCell>
      <TableCell className={CELL}>{NUMBER_TYPE[n.type] ?? n.type}</TableCell>
      <TableCell className={CELL}>
        <span className="flex items-center gap-1.5">
          <Capabilities voice={n.voice} sms={n.sms} mms={n.mms} />
          {/* What texts still need, on hover or focus, so the row stays one line. */}
          {warning && (
            <Tooltip>
              <TooltipTrigger asChild>
                <button
                  type="button"
                  aria-label={warning}
                  className="grid size-5 place-items-center rounded-full text-warning outline-none focus-visible:ring-2 focus-visible:ring-ring"
                >
                  <CircleAlert aria-hidden="true" className="size-4" />
                </button>
              </TooltipTrigger>
              <TooltipContent className="max-w-64">{warning}</TooltipContent>
            </Tooltip>
          )}
        </span>
      </TableCell>
      <TableCell className={CELL}>
        <span className="flex flex-col items-start gap-1.5">
          <span>{POINTS[n.points] ?? n.points}</span>
          {!n.answering && (
            <Chip variant="caption" color="warning">
              Not answering yet
            </Chip>
          )}
        </span>
      </TableCell>
      <TableCell className={CELL}>
        <span className="tabular-nums">
          {price(n.monthly_price, n.currency)}
        </span>
      </TableCell>
    </TableRow>
  );
}

function NumbersTable({ numbers }: { numbers: PhoneNumber[] }) {
  return (
    <div className="@container">
      <ul
        aria-label="Numbers"
        className="flex flex-col divide-y divide-border rounded-[22px] ring-1 ring-black/[.06] @2xl:hidden"
      >
        {numbers.map((n) => {
          const warning = smsWarning(n);
          return (
            <li key={n.number} className="flex flex-col gap-1.5 px-4 py-3">
              <span className="flex items-center justify-between gap-3">
                <span className="text-[14px] font-medium tabular-nums">
                  {formatPhone(n.number)}
                </span>
                <span className="text-[12px] text-muted-foreground tabular-nums">
                  {monthly(n.monthly_price, n.currency)}
                </span>
              </span>
              <span className="text-[12px] text-muted-foreground">
                {[
                  NUMBER_TYPE[n.type] ?? n.type,
                  n.label,
                  POINTS[n.points] ?? n.points,
                ]
                  .filter(Boolean)
                  .join(" · ")}
              </span>
              <span className="flex flex-wrap items-center gap-1.5">
                <Capabilities voice={n.voice} sms={n.sms} mms={n.mms} />
                {!n.answering && (
                  <Chip variant="caption" color="warning">
                    Not answering yet
                  </Chip>
                )}
              </span>
              {warning && (
                <span className="text-[12px] text-muted-foreground">
                  {warning}
                </span>
              )}
            </li>
          );
        })}
      </ul>
      <div className="hidden @2xl:block">
        <Table className="table-fixed border-separate border-spacing-0">
          <colgroup>
            {COLUMNS.map((c) => (
              <col key={c.label} style={{ width: c.width }} />
            ))}
          </colgroup>
          <TableHeader>
            <TableRow className="border-0 hover:bg-transparent [&>th]:border-b">
              {COLUMNS.map((c) => (
                <TableHead key={c.label} scope="col" className="bg-muted px-3">
                  {c.label}
                </TableHead>
              ))}
            </TableRow>
          </TableHeader>
          <TableBody>
            {numbers.map((n) => (
              <Row key={n.number} number={n} />
            ))}
          </TableBody>
        </Table>
      </div>
    </div>
  );
}

export function Numbers() {
  const { account, accountName, twilio } = useTwilio();
  const [numbers, setNumbers] = useState<PhoneNumber[] | null>(null);
  const [problem, setProblem] = useState<string | null>(null);

  useEffect(() => {
    let live = true;
    twilio
      .numbers(account)
      .then((found) => live && setNumbers(found))
      .catch((e: Error) => live && setProblem(e.message));
    return () => {
      live = false;
    };
  }, [twilio, account]);

  if (problem) {
    return (
      <p className={`${PANEL} text-[14px] text-muted-foreground`}>{problem}</p>
    );
  }
  if (!numbers) return <NumbersSkeleton />;
  if (!numbers.length) {
    return (
      <p className={`${PANEL} text-[14px] text-muted-foreground`}>
        {accountName} has no numbers yet. Buy one on Buy a number, or add one in
        Twilio.
      </p>
    );
  }
  return (
    <div className="flex flex-col gap-4">
      <TrunkRecording />
      <NumbersTable numbers={numbers} />
    </div>
  );
}
