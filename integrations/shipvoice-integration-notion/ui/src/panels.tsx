/**
 * Notion's own tabs (the founder, 2026-12-16): Knowledge, the pages and
 * databases the agency picked and their copy in Knowledge; Try it, a search
 * the way an agent makes one; and a word on the Account tab about signing in
 * as a guest. A client's sign-in sees all the signed-in person sees, so the
 * picked list is the only thing an agent may read, and every tab says so.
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
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
  AlertTitle,
  Button,
  Checkbox,
  Chip,
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuGroup,
  DropdownMenuItem,
  DropdownMenuTrigger,
  Empty,
  EmptyContent,
  EmptyDescription,
  EmptyHeader,
  EmptyTitle,
  Input,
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
import {
  ChevronRight,
  Database,
  FileText,
  MoreHorizontal,
  RefreshCw,
  Search,
  ShieldCheck,
} from "lucide-react";
import { useEffect, useState } from "react";
import type {
  NotionActions,
  NotionItem,
  NotionPick,
  NotionRowFilter,
  NotionSource,
  NotionSync,
  NotionTry,
} from "./host.js";

const PANEL = "rounded-[22px] bg-background p-5 ring-1 ring-black/[.06]";
const EVERY_ROW = "__every_row__";

function KindIcon({ kind }: { kind: NotionItem["kind"] }) {
  const Icon = kind === "database" ? Database : FileText;
  return (
    <Icon
      aria-hidden="true"
      className="size-4 flex-none text-muted-foreground"
    />
  );
}

/** What a source brings in, in words. */
function includes(s: Pick<NotionSource, "kind" | "subpages" | "rows">): string {
  if (s.kind === "page")
    return s.subpages ? "This page and its subpages" : "This page only";
  return s.rows
    ? `Rows where ${s.rows.property} is ${s.rows.value}`
    : "Every row";
}

const PROBLEM: Record<NotionSource["issues"][number]["problem"], string> = {
  too_big: "Too big for the knowledge limit",
  no_access: "The signed-in account can no longer open it",
};

function State({ source }: { source: NotionSource }) {
  if (source.state === "syncing") return <Chip color="soft">Syncing</Chip>;
  if (source.state === "waiting")
    return <Chip color="soft">Changed, syncs next</Chip>;
  if (source.issues.length) {
    return (
      <Chip color="warning">
        {source.issues.length} {source.issues.length === 1 ? "page" : "pages"}{" "}
        left out
      </Chip>
    );
  }
  return <Chip color="success">Synced</Chip>;
}

/** Only the rows of a database whose one property holds one value, or every row. */
function RowFilter({
  item,
  value,
  onChange,
}: {
  item: Pick<NotionItem, "title" | "properties">;
  value: NotionRowFilter | null;
  onChange: (next: NotionRowFilter | null) => void;
}) {
  const property = item.properties.find((p) => p.name === value?.property);
  return (
    <div className="flex flex-wrap items-center gap-2 text-[13px]">
      <span className="text-muted-foreground">Rows</span>
      <Select
        value={value?.property ?? EVERY_ROW}
        onValueChange={(name) => {
          const p = item.properties.find((x) => x.name === name);
          onChange(p ? { property: p.name, value: p.values[0] ?? "" } : null);
        }}
      >
        <SelectTrigger
          size="sm"
          aria-label={`Which rows of ${item.title}`}
          className="min-w-36"
        >
          <SelectValue />
        </SelectTrigger>
        <SelectContent>
          <SelectGroup>
            <SelectItem value={EVERY_ROW}>Every row</SelectItem>
            {item.properties.map((p) => (
              <SelectItem key={p.name} value={p.name}>
                Where {p.name} is
              </SelectItem>
            ))}
          </SelectGroup>
        </SelectContent>
      </Select>
      {property && value && (
        <Select
          value={value.value}
          onValueChange={(v) => onChange({ property: property.name, value: v })}
        >
          <SelectTrigger
            size="sm"
            aria-label={`${property.name} of ${item.title}`}
            className="min-w-32"
          >
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            <SelectGroup>
              {property.values.map((v) => (
                <SelectItem key={v} value={v}>
                  {v}
                </SelectItem>
              ))}
            </SelectGroup>
          </SelectContent>
        </Select>
      )}
    </div>
  );
}

/** Pick pages and databases from the workspace, as the signed-in person sees it. */
function AddPagesDialog({
  notion,
  open,
  onOpenChange,
  have,
  onAdded,
}: {
  notion: NotionActions;
  open: boolean;
  onOpenChange: (open: boolean) => void;
  have: string[];
  onAdded: (sync: NotionSync) => void;
}) {
  const toast = useToast();
  const [trail, setTrail] = useState<NotionItem[]>([]);
  const [query, setQuery] = useState("");
  const [loaded, setLoaded] = useState<{
    key: string;
    items: NotionItem[];
  } | null>(null);
  const [picks, setPicks] = useState<
    Record<string, NotionPick & { item: NotionItem }>
  >({});
  const [busy, setBusy] = useState(false);
  const under = trail.at(-1)?.id ?? null;
  const key = `${under ?? ""}|${query}`;
  // Notion lists nothing without a search: the root waits for one.
  const idle = !under && !query.trim();
  const items = idle ? [] : loaded?.key === key ? loaded.items : null;

  useEffect(() => {
    if (!open || idle) return;
    let live = true;
    const t = setTimeout(() => {
      notion
        .browse(under, query)
        .then((next) => live && setLoaded({ key, items: next }))
        .catch(() => live && setLoaded({ key, items: [] }));
    }, 150);
    return () => {
      live = false;
      clearTimeout(t);
    };
  }, [open, idle, notion, under, query, key]);

  function openPage(item: NotionItem): void {
    setQuery("");
    setTrail(query ? [item] : [...trail, item]);
  }

  function toggle(item: NotionItem, on: boolean): void {
    setPicks((now) => {
      const next = { ...now };
      if (on) next[item.id] = { id: item.id, subpages: true, rows: null, item };
      else delete next[item.id];
      return next;
    });
  }

  async function add(): Promise<void> {
    setBusy(true);
    try {
      const sync = await notion.add(
        Object.values(picks).map(({ id, subpages, rows }) => ({
          id,
          subpages,
          rows,
        })),
      );
      onAdded(sync);
      toast.success("Added. Their pages sync into Knowledge now.");
      setPicks({});
      setTrail([]);
      onOpenChange(false);
    } catch (e) {
      toast.error(
        reasonOf(e, "The pages were not added. Try again in a moment."),
      );
    } finally {
      setBusy(false);
    }
  }

  const chosen = Object.values(picks);
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-2xl">
        <DialogHeader>
          <DialogTitle>Add pages from Notion</DialogTitle>
          <DialogDescription>
            Agents read only what you pick here. A page comes with its subpages.
          </DialogDescription>
        </DialogHeader>
        <div className="flex flex-col gap-3">
          <div className="relative">
            <Search
              aria-hidden="true"
              className="pointer-events-none absolute top-1/2 left-3 size-4 -translate-y-1/2 text-muted-foreground"
            />
            <Input
              aria-label="Search pages"
              placeholder="Search, or paste a page link"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              className="pl-9"
            />
          </div>
          {!query && trail.length > 0 && (
            <nav
              aria-label="Where you are"
              className="flex flex-wrap items-center gap-1 text-[13px]"
            >
              <Button variant="ghost" size="sm" onClick={() => setTrail([])}>
                Search
              </Button>
              {trail.map((t, i) => (
                <span key={t.id} className="flex items-center gap-1">
                  <ChevronRight
                    aria-hidden="true"
                    className="size-3.5 text-muted-foreground"
                  />
                  <Button
                    variant="ghost"
                    size="sm"
                    onClick={() => setTrail(trail.slice(0, i + 1))}
                  >
                    {t.title}
                  </Button>
                </span>
              ))}
            </nav>
          )}
          <ul
            aria-label="Pages and databases"
            className="flex max-h-[360px] flex-col overflow-y-auto rounded-xl ring-1 ring-black/[.06]"
          >
            {items === null &&
              [0, 1, 2, 3].map((i) => (
                <li key={i} className="px-3 py-3">
                  <Skeleton className="h-4 w-1/2" />
                </li>
              ))}
            {idle && (
              <li className="px-3 py-6 text-center text-[13px] text-muted-foreground">
                Search for a page or database by name, or paste its link from
                Notion.
              </li>
            )}
            {!idle && items?.length === 0 && (
              <li className="px-3 py-6 text-center text-[13px] text-muted-foreground">
                Nothing here matches. The signed-in account may not see it.
              </li>
            )}
            {items?.map((item) => {
              const synced = have.includes(item.id);
              const pick = picks[item.id];
              return (
                <li
                  key={item.id}
                  className="flex flex-col gap-2 border-b border-black/[.04] px-3 py-2.5 last:border-b-0"
                >
                  <div className="flex items-center gap-3">
                    <Checkbox
                      aria-label={item.title}
                      checked={synced || Boolean(pick)}
                      disabled={synced}
                      onCheckedChange={(on) => toggle(item, on === true)}
                    />
                    <KindIcon kind={item.kind} />
                    <div className="flex min-w-0 flex-1 flex-col">
                      <span className="truncate text-[14px]">{item.title}</span>
                      {query && item.path && (
                        <span className="truncate text-[12px] text-muted-foreground">
                          {item.path}
                        </span>
                      )}
                    </div>
                    {synced ? (
                      <Chip variant="caption" color="success">
                        Syncing already
                      </Chip>
                    ) : item.children === null ? null : (
                      <span className="text-[12px] text-muted-foreground tabular-nums">
                        {item.children}{" "}
                        {item.kind === "database"
                          ? item.children === 1
                            ? "row"
                            : "rows"
                          : item.children === 1
                            ? "subpage"
                            : "subpages"}
                      </span>
                    )}
                    {item.kind === "page" && item.children !== 0 ? (
                      <Button
                        variant="ghost"
                        size="icon-sm"
                        aria-label={`Open ${item.title}`}
                        onClick={() => openPage(item)}
                      >
                        <ChevronRight aria-hidden="true" />
                      </Button>
                    ) : (
                      <span aria-hidden="true" className="size-8" />
                    )}
                  </div>
                  {pick &&
                    item.kind === "database" &&
                    item.properties.length > 0 && (
                      <div className="pl-7">
                        <RowFilter
                          item={item}
                          value={pick.rows}
                          onChange={(rows) =>
                            setPicks((now) => ({
                              ...now,
                              [item.id]: { ...pick, rows },
                            }))
                          }
                        />
                      </div>
                    )}
                </li>
              );
            })}
          </ul>
        </div>
        <DialogFooter>
          <Button variant="outline" onClick={() => onOpenChange(false)}>
            Cancel
          </Button>
          <Button disabled={!chosen.length || busy} onClick={() => void add()}>
            {chosen.length ? `Add ${chosen.length}` : "Add"}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

/** Change which rows of a synced database come in. */
function RowsDialog({
  notion,
  source,
  onOpenChange,
  onChanged,
}: {
  notion: NotionActions;
  source: NotionSource | null;
  onOpenChange: (open: boolean) => void;
  onChanged: (sync: NotionSync) => void;
}) {
  const toast = useToast();
  const [item, setItem] = useState<NotionItem | null>(null);
  const [rows, setRows] = useState<NotionRowFilter | null>(
    source?.rows ?? null,
  );

  useEffect(() => {
    if (!source) return;
    notion
      .browse(null, source.id)
      .then((found) => setItem(found.find((i) => i.id === source.id) ?? null))
      .catch(() => setItem(null));
  }, [notion, source]);

  async function save(): Promise<void> {
    if (!source) return;
    try {
      onChanged(await notion.change(source.id, { rows }));
      toast.success("Saved. The rows change at the next sync.");
      onOpenChange(false);
    } catch (e) {
      toast.error(reasonOf(e, "The rows were not changed."));
    }
  }

  return (
    <Dialog open={source !== null} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-md">
        <DialogHeader>
          <DialogTitle>Rows of {source?.title}</DialogTitle>
          <DialogDescription>
            Rows outside this choice leave Knowledge.
          </DialogDescription>
        </DialogHeader>
        {item ? (
          <RowFilter item={item} value={rows} onChange={setRows} />
        ) : (
          <Skeleton className="h-8 w-2/3" />
        )}
        <DialogFooter>
          <Button variant="outline" onClick={() => onOpenChange(false)}>
            Cancel
          </Button>
          <Button onClick={() => void save()}>Save</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

/** The Knowledge tab: what syncs, its state, and the pages that did not come in. */
/** Outside a host that keeps Knowledge, there is nothing to draw. */
function NoHost() {
  return (
    <p className={`${PANEL} text-[14px] text-muted-foreground`}>
      Notion syncs into Knowledge inside ShipVoice Pro.
    </p>
  );
}

export function KnowledgePanel() {
  const { notion } = useHostActions();
  return notion ? <Knowledge notion={notion} /> : <NoHost />;
}

function Knowledge({ notion }: { notion: NotionActions }) {
  const when = useWhen();
  const canChange = useCanChange();
  const toast = useToast();
  const [sync, setSync] = useState<NotionSync | null>(null);
  const [adding, setAdding] = useState(false);
  const [editing, setEditing] = useState<NotionSource | null>(null);
  const [removing, setRemoving] = useState<NotionSource | null>(null);
  const [syncing, setSyncing] = useState(false);

  useEffect(() => {
    notion
      .read()
      .then(setSync)
      .catch(() =>
        setSync({
          sources: [],
          last_synced_at: null,
          next_sync_at: null,
          folder: null,
          agents: [],
        }),
      );
  }, [notion]);

  if (!sync) return <Skeleton className="h-48 w-full rounded-[22px]" />;

  async function syncNow(): Promise<void> {
    setSyncing(true);
    try {
      setSync(await notion.syncNow());
      toast.success("Synced.");
    } catch (e) {
      toast.error(reasonOf(e, "The sync did not run. Try again in a moment."));
    } finally {
      setSyncing(false);
    }
  }

  async function remove(source: NotionSource): Promise<void> {
    try {
      setSync(await notion.remove(source.id));
      toast.success(`${source.title} no longer syncs.`);
    } catch (e) {
      toast.error(reasonOf(e, "It was not removed. Try again in a moment."));
    }
  }

  async function subpages(source: NotionSource, on: boolean): Promise<void> {
    try {
      setSync(await notion.change(source.id, { subpages: on }));
    } catch (e) {
      toast.error(reasonOf(e, "That was not changed."));
    }
  }

  async function takesRows(source: NotionSource, on: boolean): Promise<void> {
    try {
      setSync(await notion.change(source.id, { writes: on }));
      toast.success(
        on
          ? `Agents add new rows to ${source.title}.`
          : `Agents no longer add rows to ${source.title}.`,
      );
    } catch (e) {
      toast.error(reasonOf(e, "That was not changed."));
    }
  }

  const pages = sync.sources.reduce((n, s) => n + s.pages, 0);
  const issues = sync.sources.flatMap((s) => s.issues);
  const dialogs = (
    <>
      <AddPagesDialog
        notion={notion}
        open={adding}
        onOpenChange={setAdding}
        have={sync.sources.map((s) => s.id)}
        onAdded={setSync}
      />
      <RowsDialog
        key={editing?.id ?? "none"}
        notion={notion}
        source={editing}
        onOpenChange={(o) => !o && setEditing(null)}
        onChanged={setSync}
      />
      <AlertDialog
        open={removing !== null}
        onOpenChange={(o) => !o && setRemoving(null)}
      >
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>Stop syncing {removing?.title}?</AlertDialogTitle>
            <AlertDialogDescription>
              Its {removing?.pages} pages leave Knowledge, and agents stop
              answering from them. Nothing changes in Notion.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Keep it</AlertDialogCancel>
            <AlertDialogAction
              onClick={() => removing && void remove(removing)}
            >
              Stop syncing
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </>
  );

  if (!sync.sources.length) {
    return (
      <div className={PANEL}>
        <Empty>
          <EmptyHeader>
            <EmptyTitle>Nothing from Notion yet</EmptyTitle>
            <EmptyDescription>
              Pick the pages and databases agents may answer from. Nothing else
              in the workspace is read.
            </EmptyDescription>
          </EmptyHeader>
          {canChange && (
            <EmptyContent>
              <Button onClick={() => setAdding(true)}>Add pages</Button>
            </EmptyContent>
          )}
        </Empty>
        {dialogs}
      </div>
    );
  }

  return (
    <div className="flex flex-col gap-4">
      <div className={`${PANEL} flex flex-col gap-4`}>
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div className="flex flex-col gap-1">
            <h3 className="text-[15px] font-semibold">Synced into Knowledge</h3>
            <p className="text-[13px] text-muted-foreground">
              Agents answer from this copy. It refreshes every hour.
            </p>
          </div>
          {canChange && (
            <div className="flex flex-wrap gap-2">
              <Button
                variant="outline"
                disabled={syncing}
                onClick={() => void syncNow()}
              >
                <RefreshCw data-icon="inline-start" aria-hidden="true" />
                Sync now
              </Button>
              <Button onClick={() => setAdding(true)}>Add pages</Button>
            </div>
          )}
        </div>
        <dl className="grid grid-cols-2 gap-x-6 gap-y-3 text-[13px] sm:grid-cols-4">
          <div className="flex flex-col gap-0.5">
            <dt className="text-muted-foreground">Pages</dt>
            <dd className="text-[15px] font-medium tabular-nums">{pages}</dd>
          </div>
          <div className="flex flex-col gap-0.5">
            <dt className="text-muted-foreground">Last synced</dt>
            <dd className="text-[15px] font-medium">
              {sync.last_synced_at ? when(sync.last_synced_at) : "Not yet"}
            </dd>
          </div>
          <div className="flex flex-col gap-0.5">
            <dt className="text-muted-foreground">Next sync</dt>
            <dd className="text-[15px] font-medium">
              {sync.next_sync_at ? when(sync.next_sync_at) : "After the first"}
            </dd>
          </div>
          <div className="flex flex-col gap-0.5">
            <dt className="text-muted-foreground">Searched by</dt>
            <dd className="text-[15px] font-medium">
              {sync.agents.length ? (
                sync.agents.map((a, i) => (
                  <span key={a.id}>
                    <HostLink
                      to={{ agent: a.id }}
                      className="text-primary hover:underline"
                    >
                      {a.name}
                    </HostLink>
                    {i < sync.agents.length - 1 ? ", " : ""}
                  </span>
                ))
              ) : (
                <HostLink
                  to="knowledge"
                  className="text-primary hover:underline"
                >
                  No agent yet
                </HostLink>
              )}
            </dd>
          </div>
        </dl>
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>Source</TableHead>
              <TableHead>Brings in</TableHead>
              <TableHead className="text-right">Pages</TableHead>
              <TableHead>Last synced</TableHead>
              <TableHead>State</TableHead>
              {canChange && (
                <TableHead>
                  <span className="sr-only">Actions</span>
                </TableHead>
              )}
            </TableRow>
          </TableHeader>
          <TableBody>
            {sync.sources.map((s) => (
              <TableRow key={s.id}>
                <TableCell>
                  <span className="flex items-center gap-2 font-medium">
                    <KindIcon kind={s.kind} />
                    {s.title}
                    {s.writes && <Chip color="soft">Takes new rows</Chip>}
                  </span>
                </TableCell>
                <TableCell className="text-muted-foreground">
                  {includes(s)}
                </TableCell>
                <TableCell className="text-right tabular-nums">
                  {s.pages}
                </TableCell>
                <TableCell className="text-muted-foreground">
                  {s.synced_at ? when(s.synced_at) : "Not yet"}
                </TableCell>
                <TableCell>
                  <State source={s} />
                </TableCell>
                {canChange && (
                  <TableCell className="text-right">
                    <DropdownMenu>
                      <DropdownMenuTrigger asChild>
                        <Button
                          variant="ghost"
                          size="icon-sm"
                          aria-label={`${s.title} actions`}
                        >
                          <MoreHorizontal aria-hidden="true" />
                        </Button>
                      </DropdownMenuTrigger>
                      <DropdownMenuContent align="end">
                        <DropdownMenuGroup>
                          {s.kind === "page" ? (
                            <DropdownMenuItem
                              onSelect={() => void subpages(s, !s.subpages)}
                            >
                              {s.subpages
                                ? "Leave out subpages"
                                : "Bring in subpages"}
                            </DropdownMenuItem>
                          ) : (
                            <>
                              <DropdownMenuItem onSelect={() => setEditing(s)}>
                                Change rows
                              </DropdownMenuItem>
                              <DropdownMenuItem
                                onSelect={() => void takesRows(s, !s.writes)}
                              >
                                {s.writes
                                  ? "Stop adding rows here"
                                  : "Add new rows here"}
                              </DropdownMenuItem>
                            </>
                          )}
                          <DropdownMenuItem
                            variant="destructive"
                            onSelect={() => setRemoving(s)}
                          >
                            Stop syncing
                          </DropdownMenuItem>
                        </DropdownMenuGroup>
                      </DropdownMenuContent>
                    </DropdownMenu>
                  </TableCell>
                )}
              </TableRow>
            ))}
          </TableBody>
        </Table>
        <p className="text-[12px] text-muted-foreground">
          Text, headings, lists, tables and toggles are copied. Images, files
          and comments are not.
        </p>
      </div>
      {issues.length > 0 && (
        <div className={`${PANEL} flex flex-col gap-3`}>
          <div className="flex flex-col gap-1">
            <h3 className="text-[15px] font-semibold">Pages left out</h3>
            <p className="text-[13px] text-muted-foreground">
              Agents cannot answer from these until they sync.
            </p>
          </div>
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Page</TableHead>
                <TableHead>In</TableHead>
                <TableHead>Why</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {issues.map((i) => (
                <TableRow key={i.page_id}>
                  <TableCell className="font-medium">{i.title}</TableCell>
                  <TableCell className="text-muted-foreground">
                    {i.path}
                  </TableCell>
                  <TableCell>{PROBLEM[i.problem]}</TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </div>
      )}
      {dialogs}
    </div>
  );
}

/** The Try it tab: a search through Notion, inside the picked pages only. */
export function TryPanel() {
  const { notion } = useHostActions();
  return notion ? <TryIt notion={notion} /> : <NoHost />;
}

function TryIt({ notion }: { notion: NotionActions }) {
  const [question, setQuestion] = useState("");
  const [answer, setAnswer] = useState<NotionTry | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function ask(e: React.FormEvent): Promise<void> {
    e.preventDefault();
    if (!question.trim()) return;
    setBusy(true);
    setError(null);
    try {
      setAnswer(await notion.try(question));
    } catch (err) {
      setAnswer(null);
      setError(
        reasonOf(
          err,
          "Notion did not answer. Check the Account tab, then try again.",
        ),
      );
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className={`${PANEL} flex flex-col gap-4`}>
      <div className="flex flex-col gap-1">
        <h3 className="text-[15px] font-semibold">Try a question</h3>
        <p className="text-[13px] text-muted-foreground">
          Searches Notion the way an agent does, inside the picked pages only.
        </p>
      </div>
      <form onSubmit={(e) => void ask(e)} className="flex flex-wrap gap-2">
        <Input
          aria-label="Question"
          placeholder="Are you open on Saturday?"
          value={question}
          onChange={(e) => setQuestion(e.target.value)}
          className="min-w-64 flex-1"
        />
        <Button type="submit" disabled={busy || !question.trim()}>
          Search
        </Button>
      </form>
      {error && <p className="text-[13px] text-destructive">{error}</p>}
      {answer && (
        <div className="flex flex-col gap-3">
          {answer.results.length ? (
            <ul aria-label="Pages found" className="flex flex-col gap-2">
              {answer.results.map((r) => (
                <li
                  key={r.page_id}
                  className="flex flex-col gap-1 rounded-xl bg-band px-4 py-3"
                >
                  <span className="flex items-center gap-2 text-[14px] font-medium">
                    <FileText
                      aria-hidden="true"
                      className="size-4 text-muted-foreground"
                    />
                    {r.title}
                    <span className="text-[12px] font-normal text-muted-foreground">
                      in {r.path}
                    </span>
                  </span>
                  <span className="text-[13px] text-muted-foreground">
                    {r.snippet}
                  </span>
                </li>
              ))}
            </ul>
          ) : (
            <p className="text-[13px] text-muted-foreground">
              No picked page answers this. Add the page that does on the
              Knowledge tab.
            </p>
          )}
          {answer.left_out > 0 && (
            <p className="flex items-center gap-2 text-[13px] text-muted-foreground">
              <ShieldCheck aria-hidden="true" className="size-4" />
              {answer.left_out} {answer.left_out === 1 ? "match" : "matches"}{" "}
              outside the picked pages {answer.left_out === 1 ? "was" : "were"}{" "}
              left out. Agents never see {answer.left_out === 1 ? "it" : "them"}
              .
            </p>
          )}
        </div>
      )}
    </div>
  );
}

/** On the Account tab: a guest that sees only the picked pages keeps Notion strict too. */
export function GuestTip() {
  return (
    <Alert className="max-w-2xl">
      <ShieldCheck aria-hidden="true" />
      <AlertTitle>Sign in as a guest who sees only these pages</AlertTitle>
      <AlertDescription>
        The sign-in sees everything the person who signed in can open. Share the
        picked pages with a Notion guest and sign in as that guest, so Notion
        keeps the rest out as well.
      </AlertDescription>
    </Alert>
  );
}
