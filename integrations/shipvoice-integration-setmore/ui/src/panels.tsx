/**
 * Setmore's own tabs: Overview, who is coming up, and Settings, the reminders
 * that go out before an appointment, with the account the host draws beside
 * them. Both are the host's, read through its 'reminders' action.
 */
import {
  HostLink,
  reasonOf,
  useCanChange,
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
  Field,
  FieldContent,
  FieldDescription,
  FieldLabel,
  IconTile,
  Item,
  ItemActions,
  ItemContent,
  ItemDescription,
  ItemGroup,
  ItemMedia,
  ItemTitle,
  Skeleton,
  Switch,
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@shipvoice/sdk-ui/kit";
import { Mail, MessageSquare, Phone, Plus } from "lucide-react";
import { useEffect, useState } from "react";

import type {
  Reminder,
  ReminderChannel,
  RemindersActions,
  RemindersSettings,
  RemindersState,
  UpcomingAppointment,
} from "./host.js";
import { ReminderDialog } from "./ReminderDialog.js";
import { beforeName, CHANNELS, missing, newReminder } from "./words.js";

const PANEL = "rounded-[22px] bg-background p-5 ring-1 ring-black/[.06]";
const ICONS = { call: Phone, text: MessageSquare, email: Mail };

const ALONE = (
  <p className={`${PANEL} text-[14px] text-muted-foreground`}>
    Appointments and reminders show here inside ShipVoice Pro.
  </p>
);

export function OverviewPanel() {
  const { reminders } = useHostActions();
  return reminders ? <Upcoming actions={reminders} /> : ALONE;
}

export function SettingsPanel() {
  const { reminders } = useHostActions();
  return reminders ? <Reminders actions={reminders} /> : ALONE;
}

function Reminders({ actions }: { actions: RemindersActions }) {
  const toast = useToast();
  const canChange = useCanChange();
  const [state, setState] = useState<RemindersState | null>(null);
  const [failing, setFailing] = useState(false);
  const [round, setRound] = useState(0);
  const [saving, setSaving] = useState(false);
  const [open, setOpen] = useState<Reminder | null>(null);

  useEffect(() => {
    let live = true;
    actions.read().then(
      (found) => {
        if (!live) return;
        setState(found);
        setFailing(false);
      },
      () => live && setFailing(true),
    );
    return () => {
      live = false;
    };
  }, [actions, round]);

  if (failing && !state) {
    return (
      <Alert>
        <AlertTitle>Reminders could not be read</AlertTitle>
        <AlertDescription>
          <Button
            size="sm"
            variant="outline"
            onClick={() => setRound((n) => n + 1)}
          >
            Try again
          </Button>
        </AlertDescription>
      </Alert>
    );
  }
  if (!state) return <Skeleton className="h-48 w-full rounded-[22px]" />;

  async function save(change: Partial<RemindersSettings>): Promise<boolean> {
    setSaving(true);
    try {
      setState(await actions.save(change));
      return true;
    } catch (e) {
      toast.error(reasonOf(e, "That was not saved. Try again."));
      return false;
    } finally {
      setSaving(false);
    }
  }

  const needs = missing(state);
  const ordered = [...state.reminders].sort((a, b) => b.before - a.before);
  const known = state.reminders.some((r) => r.id === open?.id);
  return (
    <>
      <section
        className={`${PANEL} flex flex-col gap-4`}
        aria-labelledby="reminders-title"
      >
        <Field orientation="horizontal">
          <FieldContent>
            <FieldLabel
              id="reminders-title"
              htmlFor="reminders-on"
              className="text-[15px] font-semibold"
            >
              Reminders
            </FieldLabel>
            <FieldDescription>
              {needs && !state.on ? needs : "Sent before each appointment."}
            </FieldDescription>
          </FieldContent>
          <Switch
            id="reminders-on"
            checked={state.on}
            disabled={!canChange || saving || (!state.on && needs !== null)}
            onCheckedChange={(on) => void save({ on })}
          />
        </Field>
        {ordered.length === 0 ? (
          <Empty>
            <EmptyHeader>
              <EmptyTitle>No reminders yet</EmptyTitle>
              <EmptyDescription>
                Add a call, a text or an email.
              </EmptyDescription>
            </EmptyHeader>
          </Empty>
        ) : (
          <>
            <ItemGroup className="gap-2">
              {ordered.map((r) => (
                <ReminderRow
                  key={r.id}
                  reminder={r}
                  from={fromOf(r, state)}
                  onConfigure={canChange ? () => setOpen(r) : undefined}
                />
              ))}
            </ItemGroup>
            <p className="text-[13px] text-muted-foreground">
              The rest stop once someone answers, or the appointment is
              cancelled.
            </p>
          </>
        )}
        {canChange && (
          <Button
            size="sm"
            variant="outline"
            className="self-start"
            onClick={() => setOpen(newReminder(state.reminders))}
          >
            <Plus data-icon="inline-start" aria-hidden="true" />
            Add a reminder
          </Button>
        )}
      </section>

      {open && (
        <ReminderDialog
          key={open.id}
          reminder={open}
          state={state}
          isNew={!known}
          saving={saving}
          onClose={() => setOpen(null)}
          onSave={async (next, who) => {
            const others = state.reminders.filter((r) => r.id !== next.id);
            if (await save({ ...who, reminders: [...others, next] })) {
              setOpen(null);
            }
          }}
          onRemove={async () => {
            const left = state.reminders.filter((r) => r.id !== open.id);
            // With none left there is nothing to be on.
            const off = left.length === 0 ? { on: false } : {};
            if (await save({ reminders: left, ...off })) setOpen(null);
          }}
        />
      )}
    </>
  );
}

function fromOf(reminder: Reminder, state: RemindersState): string | null {
  if (reminder.channel === "email") {
    return (
      state.mailboxes.find((m) => m.id === state.mailbox_id)?.address ?? null
    );
  }
  return state.agents.find((a) => a.id === state.agent_id)?.name ?? null;
}

function ReminderRow({
  reminder,
  from,
  onConfigure,
}: {
  reminder: Reminder;
  from: string | null;
  onConfigure?: () => void;
}) {
  const Icon = ICONS[reminder.channel];
  const name = `${CHANNELS[reminder.channel]}, ${beforeName(reminder.before)}`;
  return (
    <Item variant="outline" role="listitem">
      <ItemMedia>
        <IconTile>
          <Icon aria-hidden="true" />
        </IconTile>
      </ItemMedia>
      <ItemContent>
        <ItemTitle>{name}</ItemTitle>
        {from && <ItemDescription>{from}</ItemDescription>}
      </ItemContent>
      {onConfigure && (
        <ItemActions>
          <Button
            size="sm"
            variant="outline"
            aria-label={`Configure ${name}`}
            onClick={onConfigure}
          >
            Configure
          </Button>
        </ItemActions>
      )}
    </Item>
  );
}

const NEXT: Record<ReminderChannel, string> = {
  call: "Call",
  text: "Text",
  email: "Email",
};

function Upcoming({ actions }: { actions: RemindersActions }) {
  const when = useWhen({
    weekday: "short",
    month: "short",
    day: "numeric",
    hour: "numeric",
    minute: "2-digit",
  });
  const [found, setFound] = useState<UpcomingAppointment[] | null>(null);
  const [failing, setFailing] = useState(false);

  useEffect(() => {
    let live = true;
    actions.upcoming().then(
      (rows) => {
        if (!live) return;
        setFound(rows);
        setFailing(false);
      },
      () => live && setFailing(true),
    );
    return () => {
      live = false;
    };
  }, [actions]);

  function standing(a: UpcomingAppointment): string {
    if (a.standing === "waiting" && a.next) {
      return `${NEXT[a.next.channel]} on ${when(a.next.at)}`;
    }
    return {
      waiting: "Waiting",
      answered: "Answered",
      done: "All sent",
      opted_out: "Asked not to be contacted",
      none: "No reminder",
    }[a.standing];
  }

  return (
    <section
      className={`${PANEL} flex flex-col gap-4`}
      aria-labelledby="upcoming-title"
    >
      <h3 id="upcoming-title" className="text-[15px] font-semibold">
        Coming up
      </h3>
      {failing ? (
        <p className="text-[14px] text-muted-foreground">
          The appointments could not be read.
        </p>
      ) : !found ? (
        <Skeleton className="h-24 w-full" />
      ) : found.length === 0 ? (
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
              <TableHead>Appointment</TableHead>
              <TableHead className="max-sm:hidden">Reminder</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {found.map((a) => (
              <TableRow key={a.id}>
                <TableCell className="font-medium whitespace-normal">
                  {a.contact_id ? (
                    <HostLink
                      to={{ contact: a.contact_id }}
                      className="hover:underline"
                    >
                      {a.name}
                    </HostLink>
                  ) : (
                    a.name
                  )}
                </TableCell>
                <TableCell className="whitespace-normal">
                  {when(a.starts_at)}
                  <span className="block text-[13px] text-muted-foreground">
                    {a.title}
                  </span>
                  <span className="block text-[13px] text-muted-foreground sm:hidden">
                    {standing(a)}
                  </span>
                </TableCell>
                <TableCell className="text-muted-foreground max-sm:hidden">
                  {standing(a)}
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      )}
    </section>
  );
}
