/**
 * Meta Lead Ads' own tabs. Overview says what a period brought and which forms
 * are read; Leads lists every lead read and what it became; Settings has its
 * tags, and the account, which the console draws under it. The leads are the
 * host's own records, read through its 'leadForms' action.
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
  Badge,
  Button,
  cn,
  Empty,
  EmptyContent,
  EmptyDescription,
  EmptyHeader,
  EmptyTitle,
  Field,
  FieldContent,
  FieldDescription,
  FieldGroup,
  FieldLabel,
  FieldSeparator,
  Input,
  InputGroup,
  InputGroupAddon,
  InputGroupInput,
  Pager,
  Select,
  SelectContent,
  SelectGroup,
  SelectItem,
  SelectTrigger,
  SelectValue,
  Skeleton,
  SortHead,
  type Sort,
  Switch,
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@shipvoice/sdk-ui/kit";
import { ChevronRight, RefreshCw, Search } from "lucide-react";
import { Fragment, useEffect, useState } from "react";

import { LeadChart } from "./chart.js";
import type {
  FormLead,
  FormLeadPage,
  FormLeadSort,
  LeadCounts,
  LeadForm,
  LeadFormsActions,
  LeadFormsSettings,
  LeadFormsState,
} from "./host.js";

const PANEL = "rounded-[22px] bg-background p-5 ring-1 ring-black/[.06]";

function useLeadForms(actions: LeadFormsActions): {
  sync: LeadFormsState | null;
  failing: boolean;
  setSync: (next: LeadFormsState) => void;
  again: () => void;
} {
  const [sync, setSync] = useState<LeadFormsState | null>(null);
  const [failing, setFailing] = useState(false);
  const [round, setRound] = useState(0);
  useEffect(() => {
    let live = true;
    actions.read().then(
      (found) => {
        if (!live) return;
        setSync(found);
        setFailing(false);
      },
      () => live && setFailing(true),
    );
    return () => {
      live = false;
    };
  }, [actions, round]);
  return { sync, failing, setSync, again: () => setRound((n) => n + 1) };
}

/** Outside a host that keeps leads, there is nothing to draw. */
function NoHost() {
  return (
    <p className={`${PANEL} text-[14px] text-muted-foreground`}>
      Leads show here inside ShipVoice Pro.
    </p>
  );
}

function NotRead({ what, again }: { what: string; again: () => void }) {
  return (
    <Alert>
      <AlertTitle>{what} could not be read</AlertTitle>
      <AlertDescription>
        <Button size="sm" variant="outline" onClick={again}>
          Try again
        </Button>
      </AlertDescription>
    </Alert>
  );
}

const PERIODS = [
  { value: "7", label: "Last 7 days" },
  { value: "14", label: "Last 14 days" },
  { value: "30", label: "Last 30 days" },
  { value: "all", label: "All time" },
];

export function OverviewPanel() {
  const { leadForms } = useHostActions();
  return leadForms ? <Overview actions={leadForms} /> : <NoHost />;
}

function Overview({ actions }: { actions: LeadFormsActions }) {
  const when = useWhen();
  const toast = useToast();
  const canChange = useCanChange();
  const { sync, failing: unread, setSync, again } = useLeadForms(actions);
  const [reading, setReading] = useState(false);
  const [period, setPeriod] = useState("7");
  const [counts, setCounts] = useState<LeadCounts | null>(null);
  const [failing, setFailing] = useState(false);
  const lastRead = sync?.last_read_at;
  const ready = sync !== null;

  // Counted again when Meta was just read.
  useEffect(() => {
    if (!ready) return;
    let live = true;
    actions
      .counts(period === "all" ? null : Number(period))
      .then((found) => {
        if (!live) return;
        setCounts(found);
        setFailing(false);
      })
      .catch(() => live && setFailing(true));
    return () => {
      live = false;
    };
  }, [actions, period, lastRead, ready]);

  if (unread && !sync) return <NotRead what="Meta Lead Ads" again={again} />;
  if (!sync) return <Skeleton className="h-48 w-full rounded-[22px]" />;

  async function readNow(): Promise<void> {
    setReading(true);
    try {
      setSync(await actions.readNow());
      toast.success("Read Meta just now.");
    } catch (e) {
      toast.error(reasonOf(e, "Meta was not read. Try again in a moment."));
    } finally {
      setReading(false);
    }
  }

  // Which page a form is on says something only when there are several.
  const manyPages = sync.pages.length > 1;
  return (
    <div className="flex flex-col gap-4">
      {sync.problem && (
        <Alert>
          <AlertTitle>Meta refused the last read</AlertTitle>
          <AlertDescription>{sync.problem}</AlertDescription>
        </Alert>
      )}
      <div className={`${PANEL} flex flex-col gap-4`}>
        <div className="flex flex-wrap items-center justify-between gap-3">
          <h3 className="sr-only">Leads</h3>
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
            <span className="text-[13px] text-muted-foreground">
              {sync.last_read_at
                ? `Last read ${when(sync.last_read_at)}`
                : "Not read yet"}
            </span>
            {canChange && (
              <Button
                variant="outline"
                size="sm"
                disabled={reading}
                onClick={() => void readNow()}
              >
                <RefreshCw data-icon="inline-start" aria-hidden="true" />
                Read now
              </Button>
            )}
          </div>
        </div>
        {failing ? (
          <p className="text-[14px] text-muted-foreground">
            The leads could not be counted.
          </p>
        ) : !counts ? (
          <Skeleton className="h-[238px] w-full" />
        ) : (
          <>
            <dl className="flex flex-col gap-0.5 text-[13px]">
              <dt className="text-muted-foreground">Leads</dt>
              <dd className="text-[15px] font-medium tabular-nums">
                {counts.leads.toLocaleString()}
              </dd>
            </dl>
            {counts.leads > 0 && (
              <LeadChart
                days={counts.days}
                label={`Leads per day, ${PERIODS.find((p) => p.value === period)!.label.toLowerCase()}`}
              />
            )}
          </>
        )}
      </div>
      <div className={`${PANEL} flex flex-col gap-4`}>
        <div className="flex flex-col gap-1">
          <h3 className="text-[15px] font-semibold">Forms</h3>
          <p className="text-[13px] text-muted-foreground">
            Each form must ask for a phone number or an email. You set this on
            the form in Meta.
          </p>
        </div>
        {sync.forms.length === 0 ? (
          <Empty>
            <EmptyHeader>
              <EmptyTitle>No forms yet</EmptyTitle>
              <EmptyDescription>
                A form shows here once it is on the page in Meta.
              </EmptyDescription>
            </EmptyHeader>
          </Empty>
        ) : (
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Form</TableHead>
                <TableHead>Asks for</TableHead>
                <TableHead className="text-right">All leads</TableHead>
                <TableHead className="text-right max-sm:hidden">
                  Last lead
                </TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {sync.forms.map((f) => (
                <TableRow key={f.id}>
                  <TableCell className="whitespace-normal">
                    <span className="font-medium">{f.name}</span>
                    {manyPages && (
                      <span className="block text-[13px] text-muted-foreground">
                        {f.page}
                      </span>
                    )}
                  </TableCell>
                  <TableCell>
                    <AsksFor form={f} />
                  </TableCell>
                  <TableCell className="text-right tabular-nums">
                    {f.leads}
                  </TableCell>
                  <TableCell className="text-right text-muted-foreground tabular-nums max-sm:hidden">
                    {f.last_lead_at ? when(f.last_lead_at) : "None yet"}
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        )}
      </div>
    </div>
  );
}

const PAGE = 10;
type Look = { q: string; sort: Sort<FormLeadSort>; offset: number };

export function LeadsPanel() {
  const { leadForms } = useHostActions();
  return leadForms ? <Leads actions={leadForms} /> : <NoHost />;
}

function Leads({ actions }: { actions: LeadFormsActions }) {
  const when = useWhen();
  const [look, setLook] = useState<Look>({
    q: "",
    sort: { by: "at", down: true },
    offset: 0,
  });
  const [page, setPage] = useState<FormLeadPage | null>(null);
  const [failing, setFailing] = useState(false);
  const [round, setRound] = useState(0);
  const [open, setOpen] = useState<string | null>(null);

  useEffect(() => {
    let live = true;
    // A search waits until typing stops, so it is one request, not one per key.
    const wait = setTimeout(
      () => {
        actions
          .leads({
            q: look.q.trim(),
            sort: look.sort.by,
            down: look.sort.down,
            offset: look.offset,
            limit: PAGE,
          })
          .then((found) => {
            if (!live) return;
            setPage(found);
            setFailing(false);
          })
          .catch(() => live && setFailing(true));
      },
      look.q ? 250 : 0,
    );
    return () => {
      live = false;
      clearTimeout(wait);
    };
  }, [actions, look, round]);

  /** Another list, or the same one another way round, is read from its start. */
  const change = (next: Partial<Look>): void => {
    setOpen(null);
    setLook((now) => ({ ...now, offset: 0, ...next }));
  };
  const sorting = {
    sort: look.sort,
    onSort: (sort: Sort<FormLeadSort>) => change({ sort }),
  };
  const looking = look.q.trim() !== "";

  return (
    <div className={`${PANEL} flex flex-col gap-4`}>
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h3 className="text-[15px] font-semibold">Leads from Meta</h3>
        <div className="flex flex-wrap items-center gap-2 max-sm:w-full">
          <InputGroup className="w-full sm:w-64">
            <InputGroupAddon>
              <Search aria-hidden="true" />
            </InputGroupAddon>
            <InputGroupInput
              aria-label="Search leads"
              placeholder="Name, phone or email"
              value={look.q}
              onChange={(e) => change({ q: e.target.value })}
            />
          </InputGroup>
        </div>
      </div>
      {failing ? (
        <NotRead what="The leads" again={() => setRound((n) => n + 1)} />
      ) : page === null ? (
        <Skeleton className="h-40 w-full" />
      ) : page.total === 0 ? (
        <Empty>
          <EmptyHeader>
            <EmptyTitle>
              {looking ? "No lead matches" : "No leads yet"}
            </EmptyTitle>
            {!looking && (
              <EmptyDescription>
                Leads show here within a minute of someone filling in a form.
              </EmptyDescription>
            )}
          </EmptyHeader>
          {looking && (
            <EmptyContent>
              <Button variant="outline" onClick={() => change({ q: "" })}>
                Show every lead
              </Button>
            </EmptyContent>
          )}
        </Empty>
      ) : (
        <Table aria-label="Leads from Meta">
          <TableHeader>
            <TableRow className="hover:bg-transparent">
              <TableHead className="w-8 px-0">
                <span className="sr-only">Form answers</span>
              </TableHead>
              <SortHead by="at" label="When" {...sorting} />
              <SortHead up by="name" label="Lead" {...sorting} />
              <SortHead
                up
                by="form"
                label="Form"
                className="max-sm:hidden"
                {...sorting}
              />
              <TableHead>Went to</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {page.leads.map((l) => (
              <Fragment key={l.id}>
                <TableRow
                  className="cursor-pointer [&>td]:align-top"
                  onClick={() => setOpen(open === l.id ? null : l.id)}
                >
                  <TableCell className="px-0 py-1">
                    <Button
                      size="icon-sm"
                      variant="ghost"
                      aria-expanded={open === l.id}
                      aria-label={`What ${l.name} filled in`}
                    >
                      <ChevronRight
                        className={cn(
                          "transition-transform",
                          open === l.id && "rotate-90",
                        )}
                      />
                    </Button>
                  </TableCell>
                  <TableCell className="text-muted-foreground max-sm:min-w-22 max-sm:whitespace-normal">
                    {when(l.at)}
                  </TableCell>
                  <TableCell className="max-sm:min-w-48 max-sm:whitespace-normal">
                    <span className="flex flex-col gap-0.5">
                      {l.contact ? (
                        <HostLink
                          className="font-medium hover:underline"
                          onClick={(e) => e.stopPropagation()}
                          to={{ contact: l.contact.id }}
                        >
                          {l.name}
                        </HostLink>
                      ) : l.prospect ? (
                        <HostLink
                          className="font-medium hover:underline"
                          onClick={(e) => e.stopPropagation()}
                          to={{ prospect: l.prospect.id }}
                        >
                          {l.name}
                        </HostLink>
                      ) : (
                        <span className="font-medium">{l.name}</span>
                      )}
                      <span className="text-[13px] text-muted-foreground">
                        {[l.phone, l.email].filter(Boolean).join(", ") ||
                          "No phone or email"}
                      </span>
                      {/* A phone has no room for the Form column. */}
                      <span className="sm:hidden">
                        <FormSaid lead={l} />
                      </span>
                    </span>
                  </TableCell>
                  <TableCell className="max-w-xs whitespace-normal max-sm:hidden">
                    <FormSaid lead={l} />
                  </TableCell>
                  <TableCell className="max-w-sm whitespace-normal">
                    <span className="flex flex-wrap gap-1.5">
                      {l.contact && <Badge variant="secondary">Contact</Badge>}
                      {l.prospect && (
                        <Badge variant="secondary">Prospect</Badge>
                      )}
                      {!l.phone && !l.email && (
                        <span className="text-muted-foreground">Not added</span>
                      )}
                    </span>
                  </TableCell>
                </TableRow>
                {open === l.id && (
                  <TableRow className="hover:bg-transparent">
                    <TableCell />
                    <TableCell colSpan={4} className="pb-5 whitespace-normal">
                      <Filled lead={l} />
                    </TableCell>
                  </TableRow>
                )}
              </Fragment>
            ))}
          </TableBody>
        </Table>
      )}
      {page && !failing && (
        <Pager
          label="Lead pages"
          offset={look.offset}
          shown={page.leads.length}
          total={page.total}
          pageSize={PAGE}
          onOffset={(offset) => change({ offset })}
        />
      )}
    </div>
  );
}

export function SettingsPanel() {
  const { leadForms } = useHostActions();
  return leadForms ? <Settings actions={leadForms} /> : <NoHost />;
}

function Settings({ actions }: { actions: LeadFormsActions }) {
  const toast = useToast();
  const canChange = useCanChange();
  const { sync, failing: unread, setSync, again } = useLeadForms(actions);
  const [tags, setTags] = useState<string | null>(null);

  if (unread && !sync) return <NotRead what="The settings" again={again} />;
  if (!sync) return <Skeleton className="h-64 w-full rounded-[22px]" />;

  async function change(next: Partial<LeadFormsSettings>): Promise<void> {
    try {
      setSync(await actions.change(next));
      toast.success("Saved.");
    } catch (e) {
      toast.error(reasonOf(e, "That was not changed."));
    }
  }

  const s = sync.settings;
  const typed = tags ?? s.tags.join(", ");
  const asList = (text: string): string[] =>
    text
      .split(",")
      .map((t) => t.trim())
      .filter(Boolean);

  return (
    <div className={`${PANEL} flex flex-col gap-4`}>
      <div className="flex flex-col gap-1">
        <h3 className="text-[15px] font-semibold">Tags</h3>
        <p className="text-[13px] text-muted-foreground">
          New leads go to Prospects. These tags are added once a lead is in
          Contacts.
        </p>
      </div>
      <FieldGroup>
        <Field className="max-w-md">
          <FieldLabel htmlFor="meta-tags">Tags for every lead</FieldLabel>
          <div className="flex gap-2">
            <Input
              id="meta-tags"
              value={typed}
              disabled={!canChange}
              placeholder="Meta lead"
              onChange={(e) => setTags(e.target.value)}
            />
            {canChange && tags !== null && tags !== s.tags.join(", ") && (
              <Button
                onClick={() =>
                  void change({ tags: asList(typed) }).then(() => setTags(null))
                }
              >
                Save
              </Button>
            )}
          </div>
          <FieldDescription>Separate tags with commas.</FieldDescription>
        </Field>
        <FieldSeparator />
        <Field orientation="horizontal">
          <FieldContent>
            <FieldLabel htmlFor="meta-tag-form">
              Tag with the form&apos;s name
            </FieldLabel>
          </FieldContent>
          <Switch
            id="meta-tag-form"
            checked={s.tag_form}
            disabled={!canChange}
            onCheckedChange={(on) => void change({ tag_form: on })}
          />
        </Field>
      </FieldGroup>
    </div>
  );
}

/** The ways to reach someone a form asks for. */
function AsksFor({ form }: { form: LeadForm }) {
  if (form.asks_phone == null || form.asks_email == null) return null;
  if (!form.asks_phone && !form.asks_email)
    return <Badge variant="destructive">No phone or email</Badge>;
  return (
    <>
      {[form.asks_phone && "Phone", form.asks_email && "Email"]
        .filter(Boolean)
        .join(", ")}
    </>
  );
}

/** Everything the form collected, in its order. */
function Filled({ lead }: { lead: FormLead }) {
  const said = [
    { question: "Name", answer: lead.name },
    { question: "Phone", answer: lead.phone },
    { question: "Email", answer: lead.email },
    ...lead.answers.map((a) => ({
      question: a.question,
      answer: a.answers.join(", "),
    })),
  ].filter((a) => a.answer);
  return (
    <dl
      aria-label={`What ${lead.name} filled in`}
      className="grid max-w-3xl gap-x-8 gap-y-3 text-[14px] max-sm:max-w-64 sm:grid-cols-2 lg:grid-cols-3"
    >
      {said.map((a) => (
        <div key={a.question} className="flex flex-col gap-0.5">
          <dt className="text-[12px] text-muted-foreground">{a.question}</dt>
          <dd className="min-w-0 break-words">{a.answer}</dd>
        </div>
      ))}
    </dl>
  );
}

/** The form someone filled in, and their answers in its order. The row
 * opens to the questions. */
function FormSaid({ lead }: { lead: FormLead }) {
  return (
    <span className="flex flex-col gap-0.5">
      <span>{lead.form}</span>
      {lead.answers.length > 0 && (
        <span className="line-clamp-2 text-[13px] text-muted-foreground">
          {lead.answers.map((a) => a.answers.join(", ")).join(", ")}
        </span>
      )}
    </span>
  );
}
