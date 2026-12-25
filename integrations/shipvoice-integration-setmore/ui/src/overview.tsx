/**
 * Setmore's Overview: the appointments booked over a period, by agents and by
 * everyone else, then who is coming up. Setmore reminds them itself.
 */
import {
  HostLink,
  reasonOf,
  useHostActions,
  useToast,
  useWhen,
} from "@shipvoice/sdk-ui";
import {
  Alert,
  AlertDescription,
  AlertTitle,
  Button,
  Empty,
  EmptyDescription,
  EmptyHeader,
  EmptyTitle,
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

import { BOOKED, BookingChart } from "./chart.js";
import type { Bookings, SetmoreActions, UpcomingAppointment } from "./host.js";

const PANEL = "rounded-[22px] bg-background p-5 ring-1 ring-black/[.06]";
const PERIODS = [
  { value: "7", label: "Last 7 days" },
  { value: "14", label: "Last 14 days" },
  { value: "30", label: "Last 30 days" },
];

type Read = { booked: Bookings; coming: UpcomingAppointment[] };

export function OverviewPanel() {
  const { setmore } = useHostActions();
  return setmore ? (
    <Overview actions={setmore} />
  ) : (
    <p className={`${PANEL} text-[14px] text-muted-foreground`}>
      Appointments show here inside ShipVoice Pro.
    </p>
  );
}

function Overview({ actions }: { actions: SetmoreActions }) {
  const when = useWhen();
  const toast = useToast();
  const [period, setPeriod] = useState("7");
  const [read, setRead] = useState<Read | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [reading, setReading] = useState(false);

  const ask = useCallback(async (): Promise<Read> => {
    const [booked, coming] = await Promise.all([
      actions.bookings(Number(period)),
      actions.upcoming(),
    ]);
    return { booked, coming };
  }, [actions, period]);

  useEffect(() => {
    let live = true;
    ask().then(
      (found) => {
        if (!live) return;
        setRead(found);
        setError(null);
      },
      (e: unknown) => live && setError(reasonOf(e, "Try again in a moment.")),
    );
    return () => {
      live = false;
    };
  }, [ask]);

  if (error) {
    return (
      <Alert variant="destructive">
        <AlertTitle>The appointments could not be read</AlertTitle>
        <AlertDescription>{error}</AlertDescription>
      </Alert>
    );
  }
  if (!read) {
    return <Skeleton aria-busy="true" className="h-64 w-full rounded-[22px]" />;
  }

  async function readNow(): Promise<void> {
    setReading(true);
    try {
      await actions.readNow();
      setRead(await ask());
      toast.success("Read Setmore just now.");
    } catch (e) {
      toast.error(reasonOf(e, "Setmore was not read. Try again in a moment."));
    } finally {
      setReading(false);
    }
  }

  const { booked, coming } = read;
  const label = PERIODS.find((p) => p.value === period)!.label;
  return (
    <div className="flex flex-col gap-4">
      <div className={`${PANEL} flex flex-col gap-4`}>
        <div className="flex flex-wrap items-center justify-between gap-3">
          <h3 className="sr-only">Appointments booked</h3>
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
            {booked.read_at && (
              <span className="text-[13px] text-muted-foreground">
                Last read {when(booked.read_at)}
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
          {(["agents", "others"] as const).map((key) => (
            <div key={key} className="flex flex-col gap-0.5">
              <dt className="flex items-center gap-1.5 text-muted-foreground">
                <span
                  aria-hidden="true"
                  className="size-2 rounded-[2px]"
                  style={{ background: BOOKED[key].color }}
                />
                {BOOKED[key].label}
              </dt>
              <dd className="text-[15px] font-medium tabular-nums">
                {booked[key].toLocaleString()}
              </dd>
            </div>
          ))}
        </dl>
        {booked.agents + booked.others > 0 && (
          <BookingChart
            days={booked.days}
            label={`Appointments booked per day, ${label.toLowerCase()}`}
          />
        )}
      </div>
      <ComingUp rows={coming} />
    </div>
  );
}

function ComingUp({ rows }: { rows: UpcomingAppointment[] }) {
  const when = useWhen({
    weekday: "short",
    month: "short",
    day: "numeric",
    hour: "numeric",
    minute: "2-digit",
  });
  return (
    <section
      className={`${PANEL} flex flex-col gap-4`}
      aria-labelledby="coming-up"
    >
      <h3 id="coming-up" className="text-[15px] font-semibold">
        Coming up
      </h3>
      {rows.length === 0 ? (
        <Empty>
          <EmptyHeader>
            <EmptyTitle>No appointments coming up</EmptyTitle>
            <EmptyDescription>
              Setmore is read every 15 minutes.
            </EmptyDescription>
          </EmptyHeader>
        </Empty>
      ) : (
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>Who</TableHead>
              <TableHead>When</TableHead>
              <TableHead className="max-sm:hidden">With</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {rows.map((a) => (
              <TableRow key={a.id}>
                <TableCell className="whitespace-normal">
                  <span className="font-medium">
                    {a.contact_id ? (
                      <HostLink
                        to={{ contact: a.contact_id }}
                        className="hover:underline"
                      >
                        {a.name}
                      </HostLink>
                    ) : (
                      (a.name ?? "No phone or email")
                    )}
                  </span>
                  <span className="block text-[13px] text-muted-foreground">
                    {a.title}
                  </span>
                </TableCell>
                <TableCell className="whitespace-normal tabular-nums">
                  {when(a.starts_at)}
                  <span className="block text-[13px] text-muted-foreground sm:hidden">
                    {a.with}
                  </span>
                </TableCell>
                <TableCell className="max-sm:hidden">{a.with}</TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      )}
    </section>
  );
}
