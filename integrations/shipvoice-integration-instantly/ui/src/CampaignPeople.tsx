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
  Empty,
  EmptyDescription,
  EmptyHeader,
  EmptyTitle,
  Field,
  FieldLabel,
  Input,
  ScrollArea,
  Skeleton,
  Spinner,
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
  Tabs,
  TabsList,
  TabsTrigger,
  Textarea,
} from "@shipvoice/sdk-ui/kit";
import { useToast } from "@shipvoice/sdk-ui";
import {
  useOffers,
  usePro,
  type InboxContact,
  type InstantlyAdded,
} from "./pro.js";
import { useEffect, useState } from "react";
import { FromProspectList } from "./FromProspectList.js";
/**
 * Add people to an Instantly campaign from inside it (the founder,
 * 2026-12-17): pick contacts, then fill any variable the sequence names
 * beyond Instantly's own, such as {{report_link}}, before anyone is added.
 * Whoever would get a blank is left out with the reason, never sent a hole.
 */

type Values = Record<string, Record<string, string>>;

type PeopleProps = {
  projectId: string;
  campaignId: string;
  campaignName: string;
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onAdded: (added: number) => void;
};

/**
 * Add people to a campaign: from the host's contacts or prospect lists when it
 * keeps them (ShipVoice Pro), or by email when it does not.
 */
export function CampaignPeople(props: PeopleProps): React.JSX.Element {
  const offers = useOffers();
  return offers.contacts ? <FromContacts {...props} /> : <ByEmail {...props} />;
}

/** One address a line; Instantly leaves out anyone already in the campaign. */
function ByEmail({
  campaignId,
  campaignName,
  open,
  onOpenChange,
  onAdded,
}: PeopleProps): React.JSX.Element {
  const toast = useToast();
  const { addByEmail } = usePro();
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const emails = [
    ...new Set(
      text
        .split(/[\s,;]+/)
        .map((e) => e.trim())
        .filter((e) => e.includes("@")),
    ),
  ];

  async function add(): Promise<void> {
    setBusy(true);
    setProblem(null);
    try {
      const result = await addByEmail(campaignId, emails);
      const left = result.skipped.length;
      toast.success(
        `${result.added} added to ${campaignName}.` +
          (left ? ` ${left} already in Instantly.` : ""),
      );
      onAdded(result.added);
      setText("");
      onOpenChange(false);
    } catch (e) {
      setProblem(
        e instanceof Error ? e.message : "Instantly did not take them.",
      );
    } finally {
      setBusy(false);
    }
  }

  return (
    <Dialog open={open} onOpenChange={(o) => !busy && onOpenChange(o)}>
      <DialogContent className="sm:max-w-lg">
        <DialogHeader>
          <DialogTitle>Add people to {campaignName}</DialogTitle>
          <DialogDescription>
            One email a line. Anyone already in the campaign is left out.
          </DialogDescription>
        </DialogHeader>
        {problem && (
          <Alert variant="destructive">
            <AlertDescription>{problem}</AlertDescription>
          </Alert>
        )}
        <Field>
          <FieldLabel htmlFor="people-emails">Emails</FieldLabel>
          <Textarea
            id="people-emails"
            rows={8}
            value={text}
            onChange={(e) => setText(e.target.value)}
          />
        </Field>
        <DialogFooter>
          <Button
            disabled={busy || emails.length === 0}
            onClick={() => void add()}
          >
            {busy && <Spinner data-icon="inline-start" />}
            Add {emails.length || ""}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

function FromContacts({
  projectId,
  campaignId,
  campaignName,
  open,
  onOpenChange,
  onAdded,
}: PeopleProps): React.JSX.Element {
  const toast = useToast();
  const offers = useOffers();
  const { listContacts, addToInstantlyCampaign } = usePro();
  const [q, setQ] = useState("");
  const [contacts, setContacts] = useState<InboxContact[] | null>(null);
  const [picked, setPicked] = useState<Map<string, InboxContact>>(new Map());
  // After Next: the sequence's own variables and what each person would get.
  const [checked, setChecked] = useState<InstantlyAdded | null>(null);
  const [values, setValues] = useState<Values>({});
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  // Contacts, or a prospect list (the founder, 2026-12-19; planned).
  const [from, setFrom] = useState<"contacts" | "list">("contacts");

  useEffect(() => {
    if (!open) return;
    let live = true;
    const wait = setTimeout(() => {
      listContacts({ limit: 50, offset: 0, q, everyone: true })
        .then((r) => live && setContacts(r.contacts.filter((c) => c.email)))
        .catch(() => live && setProblem("Contacts could not be read."));
    }, 200);
    return () => {
      live = false;
      clearTimeout(wait);
    };
  }, [open, q]);

  function toggle(c: InboxContact, on: boolean): void {
    setPicked((all) => {
      const next = new Map(all);
      if (on) next.set(c.id, c);
      else next.delete(c.id);
      return next;
    });
  }

  function done(result: InstantlyAdded): void {
    const left = result.skipped.length;
    toast.success(
      `${result.added} added to ${campaignName}.` +
        (left
          ? ` ${left} left out: ${result.skipped.map((s) => `${s.name} (${s.reason})`).join(", ")}.`
          : ""),
    );
    onAdded(result.added);
    onOpenChange(false);
  }

  async function next(): Promise<void> {
    setBusy(true);
    setProblem(null);
    try {
      const ids = [...picked.keys()];
      const found = await addToInstantlyCampaign(projectId, campaignId, ids, {
        check: true,
      });
      if (!found.variables?.length) {
        done(await addToInstantlyCampaign(projectId, campaignId, ids));
        return;
      }
      setValues(
        Object.fromEntries(
          (found.people ?? []).map((p) => [p.contact_id, { ...p.values }]),
        ),
      );
      setChecked(found);
    } catch (e) {
      setProblem(e instanceof Error ? e.message : "Instantly did not answer.");
    } finally {
      setBusy(false);
    }
  }

  async function add(): Promise<void> {
    setBusy(true);
    setProblem(null);
    try {
      done(
        await addToInstantlyCampaign(
          projectId,
          campaignId,
          [...picked.keys()],
          {
            variables: values,
          },
        ),
      );
    } catch (e) {
      setProblem(
        e instanceof Error ? e.message : "Instantly did not take them.",
      );
    } finally {
      setBusy(false);
    }
  }

  const nameOf = (p: { contact_id: string; name: string }): string => {
    const c = picked.get(p.contact_id);
    return c?.name ?? c?.email ?? p.name;
  };
  const variables = checked?.variables ?? [];
  const people = checked?.people ?? [];
  const blank = people.filter((p) =>
    variables.some((v) => !values[p.contact_id]?.[v]?.trim()),
  );

  return (
    <Dialog open={open} onOpenChange={(o) => !busy && onOpenChange(o)}>
      {/* One column that never outgrows the screen; the body scrolls on a short one. */}
      <DialogContent className="max-h-[calc(100dvh-2rem)] grid-cols-[minmax(0,1fr)] overflow-y-auto sm:max-w-2xl">
        <DialogHeader>
          <DialogTitle>Add people to {campaignName}</DialogTitle>
          <DialogDescription>
            {checked
              ? "The sequence names these for each person. Anyone left blank is not added."
              : from === "list"
                ? "People on a list never in a campaign, all of them or some picked. Anyone with no email is left out."
                : "Contacts with an email. Anyone who opted out is left out."}
          </DialogDescription>
        </DialogHeader>

        {!checked && offers.prospects && (
          <Tabs
            value={from}
            onValueChange={(v) => setFrom(v as "contacts" | "list")}
          >
            <TabsList>
              <TabsTrigger value="contacts">From Contacts</TabsTrigger>
              <TabsTrigger value="list">From a prospect list</TabsTrigger>
            </TabsList>
          </Tabs>
        )}

        {!checked && from === "list" ? (
          <FromProspectList
            projectId={projectId}
            campaignId={campaignId}
            campaignName={campaignName}
            onAdded={(n) => {
              onAdded(n);
              onOpenChange(false);
            }}
          />
        ) : !checked ? (
          <div className="flex min-h-0 flex-col gap-3">
            <Input
              aria-label="Search contacts"
              value={q}
              onChange={(e) => setQ(e.target.value)}
              placeholder="Search name, email or company"
            />
            {contacts === null ? (
              <Skeleton className="h-64 w-full rounded-lg" />
            ) : contacts.length === 0 ? (
              <Empty className="border border-dashed">
                <EmptyHeader>
                  <EmptyTitle>No contacts match</EmptyTitle>
                  <EmptyDescription>
                    Find people from Contacts first.
                  </EmptyDescription>
                </EmptyHeader>
              </Empty>
            ) : (
              <ScrollArea className="h-80 rounded-lg border">
                <Table>
                  <TableHeader>
                    <TableRow>
                      <TableHead className="w-10" />
                      <TableHead>Name</TableHead>
                      <TableHead>Email</TableHead>
                    </TableRow>
                  </TableHeader>
                  <TableBody>
                    {contacts.map((c) => (
                      <TableRow key={c.id}>
                        <TableCell>
                          <Checkbox
                            aria-label={`Pick ${c.name ?? c.address}`}
                            checked={picked.has(c.id)}
                            onCheckedChange={(on) => toggle(c, on === true)}
                          />
                        </TableCell>
                        <TableCell className="font-medium">
                          {c.name ?? c.address}
                          {c.company && (
                            <span className="block text-xs text-muted-foreground">
                              {c.company}
                            </span>
                          )}
                        </TableCell>
                        <TableCell className="text-muted-foreground">
                          {c.email}
                        </TableCell>
                      </TableRow>
                    ))}
                  </TableBody>
                </Table>
              </ScrollArea>
            )}
          </div>
        ) : (
          <ScrollArea className="max-h-96 rounded-lg border">
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Person</TableHead>
                  {variables.map((v) => (
                    <TableHead key={v}>{v}</TableHead>
                  ))}
                </TableRow>
              </TableHeader>
              <TableBody>
                {people.map((p) => (
                  <TableRow key={p.contact_id}>
                    <TableCell className="font-medium">{nameOf(p)}</TableCell>
                    {variables.map((v) => (
                      <TableCell key={v}>
                        <Input
                          aria-label={`${v} for ${nameOf(p)}`}
                          value={values[p.contact_id]?.[v] ?? ""}
                          onChange={(e) =>
                            setValues((all) => ({
                              ...all,
                              [p.contact_id]: {
                                ...all[p.contact_id],
                                [v]: e.target.value,
                              },
                            }))
                          }
                        />
                      </TableCell>
                    ))}
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </ScrollArea>
        )}

        {checked && blank.length > 0 && (
          <Alert>
            <AlertDescription>
              {blank.length === 1
                ? "1 person has"
                : `${blank.length} people have`}{" "}
              a blank and will be left out.
            </AlertDescription>
          </Alert>
        )}
        {problem && (
          <Alert variant="destructive">
            <AlertDescription>{problem}</AlertDescription>
          </Alert>
        )}

        <DialogFooter
          className={from === "list" && !checked ? "hidden" : undefined}
        >
          {checked ? (
            <>
              <Button
                variant="outline"
                disabled={busy}
                onClick={() => setChecked(null)}
              >
                Back
              </Button>
              <Button
                disabled={busy || people.length === blank.length}
                onClick={() => void add()}
              >
                {busy && <Spinner data-icon="inline-start" />}
                Add {people.length - blank.length}{" "}
                {people.length - blank.length === 1 ? "person" : "people"}
              </Button>
            </>
          ) : (
            <Button
              disabled={busy || picked.size === 0}
              onClick={() => void next()}
            >
              {busy && <Spinner data-icon="inline-start" />}
              Next{picked.size ? `, ${picked.size} picked` : ""}
            </Button>
          )}
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
