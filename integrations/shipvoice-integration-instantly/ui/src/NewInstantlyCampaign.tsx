import {
  Alert,
  AlertDescription,
  Button,
  Checkbox,
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  Field,
  FieldDescription,
  FieldGroup,
  FieldLabel,
  FieldLegend,
  FieldSet,
  Input,
  Item,
  ItemContent,
  ItemDescription,
  ItemGroup,
  ItemTitle,
  Select,
  SelectContent,
  SelectGroup,
  SelectItem,
  SelectTrigger,
  SelectValue,
  Spinner,
  ToggleGroup,
  ToggleGroupItem,
} from "@shipvoice/sdk-ui/kit";
import { useToast } from "@shipvoice/sdk-ui";
import {
  extraVariables,
  useOffers,
  usePro,
  type EmailTemplate,
  type InstantlyCampaign,
  type InstantlyMailbox,
  type InstantlyStep,
} from "./pro.js";
import { Plus } from "lucide-react";
import { useEffect, useState } from "react";
import { StepEditor } from "./StepEditor.js";
/**
 * Start a campaign from the console (the founder, 2026-12-15): its name, the
 * mailboxes it sends from, its send window and every email of its sequence.
 * It starts blank, from a template, or from a copy of another of this
 * client's campaigns (phase 139), and Save makes the whole draft in Instantly
 * in one go. Nothing is sent until someone adds people and starts it.
 */

const DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
const HOURS = Array.from(
  { length: 24 },
  (_, h) => `${String(h).padStart(2, "0")}:00`,
);
const FIRST: InstantlyStep = {
  wait_days: 0,
  variants: [{ subject: "", body: "" }],
};

type Source = "blank" | "template" | "copy";
type Window = {
  days?: number[] | null;
  from?: string | null;
  to?: string | null;
};

function emails(n: number): string {
  return n === 1 ? "1 email" : `${n} emails`;
}

/** The day each step goes out on, the first on day 0, as the sheet's canvas counts. */
function dayOf(steps: InstantlyStep[], index: number): number {
  return steps.slice(1, index + 1).reduce((sum, s) => sum + s.wait_days, 0);
}

/** The first line of an email after its greeting, to tell steps apart. */
function firstLine(body: string): string {
  const rest = body.trim().replace(/^(hi|hello|hey)\b[^,\n]*,\s*/i, "");
  return (
    rest
      .split("\n")
      .map((l) => l.trim())
      .find(Boolean) ?? ""
  );
}

export function NewInstantlyCampaign({
  projectId,
  mailboxes,
  open,
  onOpenChange,
  onCreated,
  template = null,
}: {
  projectId: string;
  mailboxes: InstantlyMailbox[];
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onCreated: (campaign: InstantlyCampaign) => void;
  /** Start from this template; key the dialog by it. */
  template?: EmailTemplate | null;
}): React.JSX.Element {
  const toast = useToast();
  const {
    listEmailTemplates,
    createInstantlyCampaign,
    listInstantlyCampaigns,
    readInstantlyCampaign,
  } = usePro();
  const offers = useOffers();
  const sending = mailboxes.filter((m) => !m.problem);
  const [source, setSource] = useState<Source>(template ? "template" : "blank");
  const [templates, setTemplates] = useState<EmailTemplate[] | null>(null);
  const [campaigns, setCampaigns] = useState<InstantlyCampaign[] | null>(null);
  const [picked, setPicked] = useState(template?.id ?? "");
  const [name, setName] = useState("");
  const [boxes, setBoxes] = useState<string[]>([]);
  const [days, setDays] = useState<string[]>(
    template?.days?.length
      ? template.days.map(String)
      : ["0", "1", "2", "3", "4"],
  );
  const [from, setFrom] = useState(template?.from ?? "09:00");
  const [to, setTo] = useState(template?.to ?? "17:00");
  const [steps, setSteps] = useState<InstantlyStep[]>(
    template?.steps.length ? template.steps : [FIRST],
  );
  const [writing, setWriting] = useState(0);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);

  useEffect(() => {
    if (!open) return;
    let live = true;
    if (offers.templates) {
      listEmailTemplates(projectId)
        .then((t) => live && setTemplates(t))
        .catch(() => live && setTemplates([]));
    }
    listInstantlyCampaigns(projectId)
      .then((c) => live && setCampaigns(c))
      .catch(() => live && setCampaigns([]));
    return () => {
      live = false;
    };
  }, [open, projectId, offers.templates]);

  function close(next: boolean): void {
    if (busy) return;
    if (!next) {
      setSource("blank");
      setPicked("");
      setName("");
      setBoxes([]);
      setSteps([FIRST]);
      setWriting(0);
      setProblem(null);
    }
    onOpenChange(next);
  }

  function startFrom(next: Source): void {
    if (!next) return;
    setSource(next);
    setPicked("");
    if (next === "blank") {
      setSteps([FIRST]);
      setWriting(0);
    }
  }

  function fill(found: InstantlyStep[], window: Window): void {
    setSteps(found.length > 0 ? found : [FIRST]);
    setWriting(0);
    if (window.days?.length) setDays(window.days.map(String));
    if (window.from) setFrom(window.from);
    if (window.to) setTo(window.to);
  }

  async function pick(id: string): Promise<void> {
    setPicked(id);
    setProblem(null);
    if (source === "template") {
      const t = templates?.find((x) => x.id === id);
      if (t) fill(t.steps, t);
      return;
    }
    try {
      const c = await readInstantlyCampaign(projectId, id);
      fill(c.steps, c);
      setName((now) => now || `${c.name} (copy)`);
    } catch {
      setProblem("That campaign could not be read from Instantly.");
    }
  }

  function toggle(id: string, on: boolean): void {
    setBoxes((now) => (on ? [...now, id] : now.filter((b) => b !== id)));
  }

  const written =
    steps.length > 0 &&
    steps[0]!.variants.every((v) => v.subject.trim()) &&
    steps.every((s) => s.variants.every((v) => v.body.trim()));
  const ready =
    name.trim() && boxes.length > 0 && days.length > 0 && from < to && written;
  const extra = extraVariables(steps);
  const choices = source === "template" ? templates : campaigns;

  async function save(): Promise<void> {
    setBusy(true);
    setProblem(null);
    try {
      const made = await createInstantlyCampaign(projectId, {
        name: name.trim(),
        mailbox_ids: boxes,
        days: days.map(Number).sort(),
        from,
        to,
        steps: steps.map((s, i) => ({
          ...s,
          wait_days: i === 0 ? 0 : s.wait_days,
        })),
        ...(source === "template" && picked ? { template_id: picked } : {}),
      });
      onCreated(made);
      toast.success(
        `${made.name} is saved in Instantly as a draft, with ${emails(steps.length)}.`,
      );
      setBusy(false);
      close(false);
    } catch (e) {
      setProblem(
        e instanceof Error ? e.message : "Instantly did not take the campaign.",
      );
      setBusy(false);
    }
  }

  return (
    <Dialog open={open} onOpenChange={close}>
      <DialogContent className="max-h-[90vh] overflow-y-auto sm:max-w-2xl">
        <DialogHeader>
          <DialogTitle>New email campaign</DialogTitle>
          <DialogDescription>
            Saved in Instantly as a draft. Nothing is sent until you add people
            and start it.
          </DialogDescription>
        </DialogHeader>
        <FieldGroup>
          <FieldSet>
            <FieldLegend variant="label">Start from</FieldLegend>
            <ToggleGroup
              type="single"
              variant="outline"
              size="sm"
              value={source}
              onValueChange={(v) => startFrom(v as Source)}
              aria-label="Start from"
            >
              <ToggleGroupItem value="blank">Blank</ToggleGroupItem>
              {offers.templates && (
                <ToggleGroupItem value="template">A template</ToggleGroupItem>
              )}
              <ToggleGroupItem value="copy">Another campaign</ToggleGroupItem>
            </ToggleGroup>
            {source !== "blank" && (
              <Field>
                <Select value={picked} onValueChange={(v) => void pick(v)}>
                  <SelectTrigger
                    aria-label={
                      source === "template" ? "Template" : "Campaign to copy"
                    }
                    disabled={!choices || choices.length === 0}
                  >
                    <SelectValue
                      placeholder={
                        choices === null
                          ? "Reading…"
                          : source === "template"
                            ? "Pick a template"
                            : "Pick a campaign to copy"
                      }
                    />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectGroup>
                      {source === "template"
                        ? (templates ?? []).map((t) => (
                            <SelectItem key={t.id} value={t.id}>
                              {t.name}
                              <span className="text-muted-foreground">
                                {emails(t.steps.length)}
                                {t.agency ? ", every client" : ""}
                              </span>
                            </SelectItem>
                          ))
                        : (campaigns ?? []).map((c) => (
                            <SelectItem key={c.id} value={c.id}>
                              {c.name}
                            </SelectItem>
                          ))}
                    </SelectGroup>
                  </SelectContent>
                </Select>
                {choices?.length === 0 && (
                  <FieldDescription>
                    {source === "template"
                      ? "No templates yet. Open any campaign and save its sequence as one."
                      : "This client has no other campaign yet."}
                  </FieldDescription>
                )}
              </Field>
            )}
          </FieldSet>
          <Field>
            <FieldLabel htmlFor="campaign-name">Name</FieldLabel>
            <Input
              id="campaign-name"
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder="Dental clinics, Ontario"
            />
          </Field>
          <FieldSet>
            <FieldLegend variant="label">Send from</FieldLegend>
            <FieldGroup className="gap-2">
              {sending.map((m) => (
                <Field key={m.id} orientation="horizontal">
                  <Checkbox
                    id={`from-${m.id}`}
                    checked={boxes.includes(m.id)}
                    onCheckedChange={(on) => toggle(m.id, on === true)}
                  />
                  <FieldLabel htmlFor={`from-${m.id}`} className="font-normal">
                    {m.address}
                    {m.sends_as_name && (
                      <span className="text-muted-foreground">
                        {m.sends_as_name}
                      </span>
                    )}
                  </FieldLabel>
                </Field>
              ))}
            </FieldGroup>
            {sending.length < mailboxes.length && (
              <FieldDescription>
                Stopped mailboxes are left off this list.
              </FieldDescription>
            )}
          </FieldSet>
          <FieldSet>
            <FieldLegend variant="label">Send window</FieldLegend>
            <ToggleGroup
              type="multiple"
              variant="outline"
              size="sm"
              value={days}
              onValueChange={setDays}
              aria-label="Days it sends on"
            >
              {DAYS.map((d, i) => (
                <ToggleGroupItem key={d} value={String(i)}>
                  {d}
                </ToggleGroupItem>
              ))}
            </ToggleGroup>
            <div className="flex items-center gap-2">
              <Select value={from} onValueChange={setFrom}>
                <SelectTrigger
                  size="sm"
                  aria-label="Starts at"
                  className="w-28"
                >
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  <SelectGroup>
                    {HOURS.map((h) => (
                      <SelectItem key={h} value={h}>
                        {h}
                      </SelectItem>
                    ))}
                  </SelectGroup>
                </SelectContent>
              </Select>
              <span className="text-[13px] text-muted-foreground">to</span>
              <Select value={to} onValueChange={setTo}>
                <SelectTrigger size="sm" aria-label="Ends at" className="w-28">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  <SelectGroup>
                    {HOURS.map((h) => (
                      <SelectItem key={h} value={h}>
                        {h}
                      </SelectItem>
                    ))}
                  </SelectGroup>
                </SelectContent>
              </Select>
              <span className="text-[13px] text-muted-foreground">
                client&apos;s time
              </span>
            </div>
          </FieldSet>
          <FieldSet>
            <FieldLegend variant="label">Emails</FieldLegend>
            <ItemGroup className="gap-2">
              {steps.map((s, i) =>
                i === writing ? (
                  <div key={i} className="rounded-lg border p-3">
                    <StepEditor
                      step={s}
                      index={i}
                      onChange={(next) =>
                        setSteps((all) =>
                          all.map((x, j) => (j === i ? next : x)),
                        )
                      }
                      onRemove={
                        i === 0
                          ? null
                          : () => {
                              setSteps((all) => all.filter((_, j) => j !== i));
                              setWriting(i - 1);
                            }
                      }
                    />
                  </div>
                ) : (
                  <Item key={i} variant="outline" size="sm" asChild>
                    <button type="button" onClick={() => setWriting(i)}>
                      <ItemContent>
                        <ItemTitle>
                          Step {i + 1}
                          <span className="font-normal text-muted-foreground">
                            Day {dayOf(steps, i)}
                            {s.variants.length > 1
                              ? `, ${s.variants.length} versions`
                              : ""}
                          </span>
                        </ItemTitle>
                        <ItemDescription>
                          {s.variants[0]?.subject ||
                            (i > 0
                              ? "Replies in the same thread"
                              : "No subject yet")}
                          {firstLine(s.variants[0]?.body ?? "")
                            ? `: ${firstLine(s.variants[0]?.body ?? "")}`
                            : ""}
                        </ItemDescription>
                      </ItemContent>
                    </button>
                  </Item>
                ),
              )}
            </ItemGroup>
            <div>
              <Button
                variant="outline"
                size="sm"
                onClick={() => {
                  setSteps((all) => [
                    ...all,
                    { wait_days: 3, variants: [{ subject: "", body: "" }] },
                  ]);
                  setWriting(steps.length);
                }}
              >
                <Plus data-icon="inline-start" />
                Add follow-up
              </Button>
            </div>
            <FieldDescription>
              {"{{firstName}}"} and {"{{companyName}}"} are filled in per
              person.
              {extra.length > 0 &&
                ` ${extra.map((v) => `{{${v}}}`).join(", ")} ${
                  extra.length === 1 ? "is" : "are"
                } asked for when people are added.`}
            </FieldDescription>
          </FieldSet>
        </FieldGroup>
        {problem && (
          <Alert variant="destructive">
            <AlertDescription>{problem}</AlertDescription>
          </Alert>
        )}
        <DialogFooter>
          <Button disabled={!ready || busy} onClick={() => void save()}>
            {busy && <Spinner data-icon="inline-start" />}
            Save as draft
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
