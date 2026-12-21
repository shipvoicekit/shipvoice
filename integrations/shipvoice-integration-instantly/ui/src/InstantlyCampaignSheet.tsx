import {
  Alert,
  AlertDescription,
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
  Button,
  DropdownMenu,
  DropdownMenuCheckboxItem,
  DropdownMenuContent,
  DropdownMenuGroup,
  DropdownMenuLabel,
  DropdownMenuTrigger,
  FieldDescription,
  Sheet,
  SheetContent,
  SheetDescription,
  SheetFooter,
  SheetHeader,
  SheetTitle,
  Skeleton,
  Spinner,
} from "@shipvoice/sdk-ui/kit";
import { useToast } from "@shipvoice/sdk-ui";
import {
  useOffers,
  usePro,
  type InstantlyCampaign,
  type InstantlyCampaignDetail,
  type InstantlyMailbox,
  type InstantlyStep,
} from "./pro.js";
import { ChevronDown, Plus } from "lucide-react";
import { useEffect, useState } from "react";
import { CampaignPeople } from "./CampaignPeople.js";
import { SaveTemplateDialog } from "./SaveTemplateDialog.js";
import { SequenceCanvas } from "./SequenceCanvas.js";
import { StepEditor } from "./StepEditor.js";
/**
 * A campaign's sequence, written from the console (the founder, 2026-12-16):
 * each step's wait, and its email in one or more versions, two or more
 * making an A/B test. Saved to Instantly, which keeps sending it. The steps
 * sit on a canvas, and the one picked is written beside it.
 *
 * The campaign is also run from here (the founder, 2026-12-17): which
 * mailboxes send it, who is in it, and Start, so nobody hunts for them.
 */

const DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];

function sendWindow(
  c: InstantlyCampaignDetail,
  boxes: InstantlyMailbox[],
): string {
  const days = c.days.map((d) => DAYS[d]).join(", ");
  const from =
    c.mailbox_ids.length === 1
      ? "1 mailbox"
      : `${c.mailbox_ids.length} mailboxes`;
  const names = boxes
    .filter((b) => c.mailbox_ids.includes(b.address.toLowerCase()))
    .map((b) => b.address)
    .join(", ");
  if (c.mailbox_ids.length === 0)
    return `Sends ${days}, ${c.from} to ${c.to}. No mailbox yet.`;
  return `Sends ${days}, ${c.from} to ${c.to}, from ${names || from}. Anyone who replies gets no more steps.`;
}

export function InstantlyCampaignSheet({
  projectId,
  campaign,
  mailboxes,
  onOpenChange,
  onChanged,
}: {
  projectId: string;
  /** The campaign to open; null closes the sheet. Key the sheet by it. */
  campaign: InstantlyCampaign | null;
  mailboxes: InstantlyMailbox[];
  onOpenChange: (open: boolean) => void;
  /** Its status or count changed here, for the list behind the sheet. */
  onChanged?: (campaign: InstantlyCampaign) => void;
}): React.JSX.Element {
  const toast = useToast();
  const {
    readInstantlyCampaign,
    runInstantlyCampaign,
    saveInstantlySequence,
    setInstantlyCampaignMailboxes,
  } = usePro();
  const offers = useOffers();
  const [read, setRead] = useState<InstantlyCampaignDetail | null>(null);
  const [steps, setSteps] = useState<InstantlyStep[]>([]);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const [picked, setPicked] = useState(0);
  const [adding, setAdding] = useState(false);
  const [starting, setStarting] = useState(false);
  const [keeping, setKeeping] = useState(false);
  const at = Math.min(picked, Math.max(steps.length - 1, 0));

  useEffect(() => {
    if (!campaign) return;
    let live = true;
    readInstantlyCampaign(projectId, campaign.id)
      .then((c) => {
        if (!live) return;
        setRead(c);
        setSteps(c.steps);
      })
      .catch(
        () =>
          live && setProblem("The campaign could not be read from Instantly."),
      );
    return () => {
      live = false;
    };
  }, [projectId, campaign]);

  const changed =
    read !== null && JSON.stringify(read.steps) !== JSON.stringify(steps);
  const ready =
    steps.length > 0 &&
    steps[0]!.variants.every((v) => v.subject.trim()) &&
    steps.every((s) => s.variants.every((v) => v.body.trim()));

  function noteChange(next: InstantlyCampaignDetail): void {
    setRead(next);
    onChanged?.(next);
  }

  async function sendFrom(address: string, on: boolean): Promise<void> {
    if (!campaign || !read) return;
    const now = read.mailbox_ids;
    const want = on
      ? [...now, address.toLowerCase()]
      : now.filter((a) => a !== address.toLowerCase());
    setBusy(true);
    setProblem(null);
    try {
      noteChange(
        await setInstantlyCampaignMailboxes(projectId, campaign.id, want),
      );
    } catch (e) {
      setProblem(
        e instanceof Error
          ? e.message
          : "Instantly did not take the mailboxes.",
      );
    } finally {
      setBusy(false);
    }
  }

  async function refresh(): Promise<void> {
    if (!campaign) return;
    try {
      noteChange(await readInstantlyCampaign(projectId, campaign.id));
    } catch {
      // The list shows the count on its next read.
    }
  }

  async function start(): Promise<void> {
    if (!campaign || !read) return;
    setBusy(true);
    setProblem(null);
    try {
      const ran = await runInstantlyCampaign(projectId, campaign.id, "start");
      noteChange({ ...read, ...ran });
      toast.success(
        `${campaign.name} is started. Instantly sends on its schedule.`,
      );
    } catch (e) {
      setProblem(
        e instanceof Error ? e.message : "Instantly did not start it.",
      );
    } finally {
      setBusy(false);
      setStarting(false);
    }
  }

  async function save(): Promise<void> {
    if (!campaign) return;
    setBusy(true);
    setProblem(null);
    try {
      const saved = await saveInstantlySequence(projectId, campaign.id, steps);
      setRead(saved);
      setSteps(saved.steps);
      toast.success(`${campaign.name}'s sequence is saved in Instantly.`);
    } catch (e) {
      setProblem(
        e instanceof Error ? e.message : "Instantly did not take the sequence.",
      );
    } finally {
      setBusy(false);
    }
  }

  return (
    <Sheet
      open={campaign !== null}
      onOpenChange={(o) => !busy && onOpenChange(o)}
    >
      <SheetContent className="data-[side=right]:w-full data-[side=right]:sm:max-w-6xl">
        <SheetHeader>
          <SheetTitle>{campaign?.name}</SheetTitle>
          <SheetDescription>
            {read
              ? sendWindow(read, mailboxes)
              : "Reading the campaign from Instantly."}
          </SheetDescription>
        </SheetHeader>
        {read && (
          <div className="flex flex-wrap items-center gap-2 px-4">
            <DropdownMenu>
              <DropdownMenuTrigger asChild>
                <Button variant="outline" size="sm" disabled={busy}>
                  {read.mailbox_ids.length === 0
                    ? "Pick mailboxes"
                    : read.mailbox_ids.length === 1
                      ? "1 mailbox"
                      : `${read.mailbox_ids.length} mailboxes`}
                  <ChevronDown data-icon="inline-end" />
                </Button>
              </DropdownMenuTrigger>
              <DropdownMenuContent align="start" className="w-72">
                <DropdownMenuGroup>
                  <DropdownMenuLabel>Sends from</DropdownMenuLabel>
                  {mailboxes.map((b) => (
                    <DropdownMenuCheckboxItem
                      key={b.id}
                      checked={read.mailbox_ids.includes(
                        b.address.toLowerCase(),
                      )}
                      onCheckedChange={(on) =>
                        void sendFrom(b.address, on === true)
                      }
                      onSelect={(e) => e.preventDefault()}
                    >
                      {b.address}
                    </DropdownMenuCheckboxItem>
                  ))}
                </DropdownMenuGroup>
              </DropdownMenuContent>
            </DropdownMenu>
            <span className="text-sm text-muted-foreground">
              {read.leads === 1 ? "1 person" : `${read.leads} people`}
            </span>
            <Button
              variant="outline"
              size="sm"
              disabled={busy}
              onClick={() => setAdding(true)}
            >
              <Plus data-icon="inline-start" />
              Add people
            </Button>
          </div>
        )}
        <div className="grid min-h-0 flex-1 gap-4 px-4 md:grid-cols-[minmax(0,5fr)_minmax(0,6fr)]">
          {!read && !problem && (
            <Skeleton className="h-[28rem] w-full rounded-lg md:col-span-2" />
          )}
          {read && (
            <SequenceCanvas
              steps={steps}
              selected={at}
              onSelect={setPicked}
              onAdd={() => {
                setSteps((all) => [
                  ...all,
                  { wait_days: 3, variants: [{ subject: "", body: "" }] },
                ]);
                setPicked(steps.length);
              }}
            />
          )}
          {read && steps[at] && (
            <div className="flex min-w-0 flex-col gap-3 overflow-y-auto">
              <StepEditor
                key={at}
                step={steps[at]}
                index={at}
                onChange={(next) =>
                  setSteps((all) => all.map((x, j) => (j === at ? next : x)))
                }
                onRemove={
                  at === 0
                    ? null
                    : () => {
                        setSteps((all) => all.filter((_, j) => j !== at));
                        setPicked(at - 1);
                      }
                }
              />
              <FieldDescription>
                {"{{firstName}}"} and {"{{companyName}}"} are filled in per
                person. Any other, such as {"{{report_link}}"}, is asked for
                when people are added. Versions of a step are sent in turn, and
                Instantly reports which gets more replies.
              </FieldDescription>
            </div>
          )}
          {problem && (
            <Alert variant="destructive" className="md:col-span-2">
              <AlertDescription>{problem}</AlertDescription>
            </Alert>
          )}
        </div>
        <SheetFooter className="flex-row justify-end gap-2">
          {read && offers.templates && (
            <Button
              variant="ghost"
              className="mr-auto"
              disabled={!ready || busy}
              onClick={() => setKeeping(true)}
            >
              Save as template
            </Button>
          )}
          <Button
            variant="outline"
            disabled={!changed || !ready || busy}
            onClick={() => void save()}
          >
            {busy && <Spinner data-icon="inline-start" />}
            Save sequence
          </Button>
          {read && read.status !== "active" && (
            <Button
              disabled={
                busy ||
                changed ||
                read.mailbox_ids.length === 0 ||
                read.leads === 0
              }
              onClick={() => setStarting(true)}
            >
              Start
            </Button>
          )}
        </SheetFooter>
        {campaign && (
          <CampaignPeople
            projectId={projectId}
            campaignId={campaign.id}
            campaignName={campaign.name}
            open={adding}
            onOpenChange={setAdding}
            onAdded={() => void refresh()}
          />
        )}
        {read && keeping && (
          <SaveTemplateDialog
            projectId={projectId}
            name={read.name}
            steps={steps}
            days={read.days}
            from={read.from}
            to={read.to}
            open={keeping}
            onOpenChange={setKeeping}
          />
        )}
        <AlertDialog
          open={starting}
          onOpenChange={(o) => !busy && setStarting(o)}
        >
          <AlertDialogContent>
            <AlertDialogHeader>
              <AlertDialogTitle>Start {campaign?.name}?</AlertDialogTitle>
              <AlertDialogDescription>
                Instantly starts emailing{" "}
                {read?.leads === 1 ? "1 person" : `${read?.leads} people`} on
                the campaign&apos;s schedule. You can pause it any time.
              </AlertDialogDescription>
            </AlertDialogHeader>
            <AlertDialogFooter>
              <AlertDialogCancel disabled={busy}>Cancel</AlertDialogCancel>
              <AlertDialogAction disabled={busy} onClick={() => void start()}>
                Start
              </AlertDialogAction>
            </AlertDialogFooter>
          </AlertDialogContent>
        </AlertDialog>
      </SheetContent>
    </Sheet>
  );
}
