/**
 * Gmail's Overview: the mail received and sent over a period, and each
 * mailbox's part in it. Only mail with this client's contacts is counted.
 */
import {
  reasonOf,
  useHostActions,
  useToast,
  useWhen,
  type MailOverview,
} from "@shipvoice/sdk-ui";
import {
  Alert,
  AlertDescription,
  AlertTitle,
  Button,
  Select,
  SelectContent,
  SelectGroup,
  SelectItem,
  SelectTrigger,
  SelectValue,
  Skeleton,
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@shipvoice/sdk-ui/kit";
import { RefreshCw } from "lucide-react";
import { useCallback, useEffect, useState } from "react";

import { MAIL, MailChart } from "./chart.js";
import { NoMailbox } from "./settings.js";

const PANEL = "rounded-[22px] bg-background p-5 ring-1 ring-black/[.06]";
const PERIODS = [
  { value: "7", label: "Last 7 days" },
  { value: "14", label: "Last 14 days" },
  { value: "30", label: "Last 30 days" },
];

const count = (n: number | null): string =>
  n === null ? "Private" : n.toLocaleString();

export function OverviewPanel() {
  const mail = useHostActions().teamMailboxes;
  const when = useWhen();
  const toast = useToast();
  const [period, setPeriod] = useState("7");
  const [read, setRead] = useState<MailOverview | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [reading, setReading] = useState(false);

  const ask = useCallback(
    () => mail?.overview(Number(period)) ?? Promise.resolve(null),
    [mail, period],
  );

  useEffect(() => {
    let live = true;
    ask()
      .then((found) => {
        if (!live) return;
        setRead(found);
        setError(null);
      })
      .catch(
        (e: unknown) => live && setError(reasonOf(e, "Try again in a moment.")),
      );
    return () => {
      live = false;
    };
  }, [ask]);

  if (error) {
    return (
      <Alert variant="destructive">
        <AlertTitle>The mail could not be read</AlertTitle>
        <AlertDescription>{error}</AlertDescription>
      </Alert>
    );
  }
  if (!read) {
    return <Skeleton aria-busy="true" className="h-64 w-full rounded-[22px]" />;
  }
  if (read.mailboxes.length === 0) return <NoMailbox />;

  async function readNow(): Promise<void> {
    if (!mail) return;
    setReading(true);
    try {
      await mail.readNow();
      setRead(await ask());
      toast.success("Read the mailboxes just now.");
    } catch (e) {
      toast.error(
        reasonOf(e, "The mailboxes were not read. Try again in a moment."),
      );
    } finally {
      setReading(false);
    }
  }

  const label = PERIODS.find((p) => p.value === period)!.label;
  return (
    <div className="flex flex-col gap-4">
      {read.mailboxes
        .filter((box) => box.status !== "connected" || box.problem)
        .map((box) => (
          <Alert key={box.id}>
            <AlertTitle>{box.address} is not being read</AlertTitle>
            <AlertDescription>
              {box.problem ?? "Its owner has to sign in again."}
            </AlertDescription>
          </Alert>
        ))}
      <div className={`${PANEL} flex flex-col gap-4`}>
        <div className="flex flex-wrap items-center justify-between gap-3">
          <h3 className="sr-only">Emails</h3>
          <Select value={period} onValueChange={setPeriod}>
            <SelectTrigger size="sm" aria-label="Period">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              <SelectGroup>
                {PERIODS.map((p) => (
                  <SelectItem key={p.value} value={p.value}>
                    {p.label}
                  </SelectItem>
                ))}
              </SelectGroup>
            </SelectContent>
          </Select>
          <div className="flex items-center gap-3">
            {read.read_at && (
              <span className="text-[13px] text-muted-foreground">
                Last read {when(read.read_at)}
              </span>
            )}
            <Button
              variant="outline"
              size="sm"
              disabled={reading}
              onClick={() => void readNow()}
            >
              <RefreshCw data-icon="inline-start" aria-hidden="true" />
              Read now
            </Button>
          </div>
        </div>
        <dl className="flex gap-8 text-[13px]">
          {(["received", "sent"] as const).map((key) => (
            <div key={key} className="flex flex-col gap-0.5">
              <dt className="flex items-center gap-1.5 text-muted-foreground">
                <span
                  aria-hidden="true"
                  className="size-2 rounded-[2px]"
                  style={{ background: MAIL[key].color }}
                />
                {MAIL[key].label}
              </dt>
              <dd className="text-[15px] font-medium tabular-nums">
                {read[key].toLocaleString()}
              </dd>
            </div>
          ))}
        </dl>
        {read.received + read.sent > 0 && (
          <MailChart
            days={read.days}
            label={`Emails received and sent per day, ${label.toLowerCase()}`}
          />
        )}
      </div>
      <div className={`${PANEL} flex flex-col gap-4`}>
        <div className="flex flex-col gap-1">
          <h3 className="text-[15px] font-semibold">Mailboxes</h3>
          <p className="text-[13px] text-muted-foreground">
            {label}. Only email with this client&apos;s contacts.
          </p>
        </div>
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>Mailbox</TableHead>
              <TableHead className="text-right">Received</TableHead>
              <TableHead className="text-right">Sent</TableHead>
              <TableHead className="text-right max-sm:hidden">
                Last read
              </TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {read.mailboxes.map((box) => (
              <TableRow key={box.id}>
                <TableCell className="whitespace-normal">
                  <span className="font-medium break-all">{box.address}</span>
                  <span className="block text-[13px] text-muted-foreground">
                    {box.mine ? "You" : (box.owner_name ?? "A teammate")}
                  </span>
                </TableCell>
                <TableCell className="text-right tabular-nums">
                  {count(box.received)}
                </TableCell>
                <TableCell className="text-right tabular-nums">
                  {count(box.sent)}
                </TableCell>
                <TableCell className="text-right text-muted-foreground tabular-nums max-sm:hidden">
                  {box.last_read_at ? when(box.last_read_at) : "Not yet"}
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </div>
    </div>
  );
}
