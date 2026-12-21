import {
  Button,
  Checkbox,
  DialogFooter,
  Empty,
  EmptyDescription,
  EmptyHeader,
  EmptyTitle,
  Field,
  FieldLabel,
  ScrollArea,
  Select,
  SelectContent,
  SelectGroup,
  SelectItem,
  SelectTrigger,
  SelectValue,
  Skeleton,
  Spinner,
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
  ToggleGroup,
  ToggleGroupItem,
} from "@shipvoice/sdk-ui/kit";
import { useToast } from "@shipvoice/sdk-ui";
import { usePro, type ListedProspect, type ProspectList } from "./pro.js";
import { useEffect, useState } from "react";
import { EmailState } from "./email-state.js";
import { Chip } from "./chip.js";
/**
 * Add people to an Instantly campaign from a prospect list (the founder,
 * 2026-12-19). Only people never in a campaign go: a prospect gets one
 * campaign, ever, and someone skipped or now a contact never goes. Everyone
 * new on the list, or some of them picked, are the two choices. The count
 * going to Instantly is shown before anything is sent, and anyone with no
 * email is left out and counted (docs/specs/prospect-lists.md).
 */

type How = "fresh" | "pick";

export function FromProspectList({
  projectId,
  campaignId,
  campaignName,
  onAdded,
}: {
  projectId: string;
  campaignId: string;
  campaignName: string;
  onAdded: (added: number) => void;
}): React.JSX.Element {
  const toast = useToast();
  const { listProspectLists, listProspects, sendToCampaign } = usePro();
  const [lists, setLists] = useState<ProspectList[] | null | undefined>(
    undefined,
  );
  const [listId, setListId] = useState("");
  const [rows, setRows] = useState<{
    list: string;
    people: ListedProspect[];
  } | null>(null);
  const [how, setHow] = useState<How>("fresh");
  const [picked, setPicked] = useState<Set<string>>(new Set());
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    let live = true;
    listProspectLists(projectId)
      .then((s) => {
        if (!live) return;
        const withPeople = s ? s.lists.filter((l) => l.count > 0) : null;
        setLists(withPeople);
        setListId((now) => now || withPeople?.[0]?.id || "");
      })
      .catch(() => live && setLists(null));
    return () => {
      live = false;
    };
  }, [projectId]);

  useEffect(() => {
    if (!listId) return;
    let live = true;
    listProspects(projectId, listId)
      .then(
        (r) => live && setRows({ list: listId, people: r?.prospects ?? [] }),
      )
      .catch(() => live && setRows({ list: listId, people: [] }));
    return () => {
      live = false;
    };
  }, [projectId, listId]);

  if (lists === undefined)
    return <Skeleton className="h-64 w-full rounded-lg" />;
  if (lists === null || lists.length === 0) {
    return (
      <Empty className="border border-dashed">
        <EmptyHeader>
          <EmptyTitle>
            {lists === null ? "Prospect lists are planned" : "No list yet"}
          </EmptyTitle>
          <EmptyDescription>
            Save people to a list from Find people on Contacts, then add the
            list here.
          </EmptyDescription>
        </EmptyHeader>
      </Empty>
    );
  }

  const people = rows?.list === listId ? rows.people : null;
  const all = people ?? [];
  // One campaign ever: only people never in one, not skipped and not yet a
  // contact, can go.
  const fresh = all.filter((p) => p.status === "new");
  const chosen =
    how === "fresh" ? fresh : fresh.filter((p) => picked.has(p.id));
  const noEmail = chosen.filter((p) => !p.email).length;
  const sending = chosen.filter((p) => p.email);
  const going = sending.length;
  // Picking shows only who can go; otherwise the whole list, with where each stands.
  const listed = how === "pick" ? fresh : all;

  function toggle(id: string, on: boolean): void {
    setPicked((now) => {
      const next = new Set(now);
      if (on) next.add(id);
      else next.delete(id);
      return next;
    });
  }

  async function add(): Promise<void> {
    setBusy(true);
    try {
      const r = await sendToCampaign(projectId, campaignId, {
        prospect_ids: sending.map((p) => p.id),
      });
      toast.success(
        `${r.added} going to Instantly in ${campaignName}.` +
          (r.instantly_skipped > 0
            ? ` ${r.instantly_skipped} already in Instantly, so not sent again.`
            : ""),
      );
      onAdded(r.added);
    } catch (e) {
      toast.error(
        e instanceof Error ? e.message : "Instantly did not take them.",
      );
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="flex min-h-0 flex-col gap-3">
      <div className="flex flex-wrap items-end gap-3">
        <Field className="w-full sm:w-72">
          <FieldLabel htmlFor="from-list">List</FieldLabel>
          <Select
            value={listId}
            onValueChange={(v) => {
              setListId(v);
              setPicked(new Set());
            }}
          >
            <SelectTrigger
              id="from-list"
              className="w-full data-[size=default]:h-9"
            >
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              <SelectGroup>
                {lists.map((l) => (
                  <SelectItem key={l.id} value={l.id}>
                    {l.name} · {l.count}
                  </SelectItem>
                ))}
              </SelectGroup>
            </SelectContent>
          </Select>
        </Field>
        <ToggleGroup
          type="single"
          variant="outline"
          size="sm"
          aria-label="Everyone new or some people"
          value={how}
          onValueChange={(v) => v && setHow(v as How)}
          className="h-9 max-w-full overflow-x-auto"
        >
          <ToggleGroupItem value="fresh" className="px-3">
            Not in a campaign yet ({fresh.length})
          </ToggleGroupItem>
          <ToggleGroupItem value="pick" className="px-3">
            Pick people
          </ToggleGroupItem>
        </ToggleGroup>
      </div>

      {people === null ? (
        <Skeleton className="h-64 w-full rounded-lg" />
      ) : (
        <ScrollArea className="h-[min(18rem,40dvh)] rounded-lg border">
          <Table>
            <TableHeader>
              <TableRow>
                {how === "pick" && (
                  <TableHead className="w-11 [&:has([role=checkbox])]:pr-3" />
                )}
                <TableHead>Name</TableHead>
                <TableHead>Email</TableHead>
                <TableHead>Status</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {listed.map((p) => (
                <TableRow key={p.id}>
                  {how === "pick" && (
                    <TableCell
                      className="w-11 [&:has([role=checkbox])]:pr-3"
                      onClick={(e) => {
                        // The whole cell is the hit area, not only the box.
                        if (e.target === e.currentTarget)
                          toggle(p.id, !picked.has(p.id));
                      }}
                    >
                      <Checkbox
                        aria-label={`Pick ${p.name}`}
                        checked={picked.has(p.id)}
                        onCheckedChange={(on) => toggle(p.id, on === true)}
                      />
                    </TableCell>
                  )}
                  <TableCell className="font-medium">
                    {p.name}
                    <span className="block text-xs font-normal text-muted-foreground">
                      {p.title}, {p.company}
                    </span>
                  </TableCell>
                  <TableCell>
                    <EmailState p={p} />
                  </TableCell>
                  <TableCell className="text-[13px] text-muted-foreground">
                    <StandsChip p={p} campaignId={campaignId} />
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </ScrollArea>
      )}

      <p
        aria-live="polite"
        className="text-[13px] text-muted-foreground tabular-nums"
      >
        <b className="font-semibold text-foreground">{going}</b> going to
        Instantly
        {how === "fresh" && `, everyone on the list never in a campaign`}
        {noEmail > 0 && `, ${noEmail} with no email left out`}
        {all.length > fresh.length &&
          `. ${all.length - fresh.length} already reached, skipped or a contact never go again`}
        .
      </p>

      {/* Stays in view while a short screen scrolls the dialog. */}
      <DialogFooter className="sticky -bottom-6 -mx-6 -mb-6 bg-popover px-6 pt-3 pb-6">
        <Button disabled={busy || going === 0} onClick={() => void add()}>
          {busy && <Spinner data-icon="inline-start" />}
          Add {going} to Instantly
        </Button>
      </DialogFooter>
    </div>
  );
}

/** Where one prospect stands, as this dialog names it. */
function StandsChip({
  p,
  campaignId,
}: {
  p: ListedProspect;
  campaignId: string;
}): React.JSX.Element {
  if (p.status === "new") return <>New</>;
  const said =
    p.status === "moved"
      ? "Now a contact"
      : p.status === "skipped"
        ? "Skipped"
        : p.campaign?.id === campaignId
          ? "In this campaign"
          : p.campaign
            ? `In ${p.campaign.name}`
            : "In a campaign";
  return (
    <Chip variant="caption" color="soft">
      {said}
    </Chip>
  );
}
