import { useToast, ReadFailure } from "@shipvoice/sdk-ui";
import {
  Segments,
  Badge,
  Button,
  DropdownMenu,
  DropdownMenuCheckboxItem,
  DropdownMenuContent,
  DropdownMenuLabel,
  DropdownMenuRadioGroup,
  DropdownMenuRadioItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
  Empty,
  EmptyDescription,
  EmptyHeader,
  EmptyMedia,
  EmptyTitle,
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
  ToggleGroupItem,
  Skeleton,
  cn,
} from "@shipvoice/sdk-ui/kit";
import { ChevronLeft, ChevronRight, ListFilter, Megaphone } from "lucide-react";
import { useEffect, useMemo, useState } from "react";

import type { Post, XTaggedPost } from "./host.js";
import {
  GROUPS,
  groupOf,
  StatusPill,
  timeOf,
  useTimes,
  useX,
  waiting,
  type StatusGroup,
  useMediaSrc,
} from "./parts.js";
import { TaggedCard, TaggedDialog, TaggedPill } from "./tagged.js";
import { PostDialog } from "./post-dialog.js";

const DAY_MS = 24 * 60 * 60 * 1000;
/** How far either side of today the tab reads. */
const SPAN_MS = 60 * DAY_MS;

type View = "grid" | "list" | "week";
type Source = "all" | "ours" | "tagged";

/** One card on the tab: the account's own post, or one that tags it. */
type Item =
  | { kind: "ours"; post: Post; at: number }
  | { kind: "tagged"; tag: XTaggedPost; at: number };

const itemKey = (i: Item): string =>
  i.kind === "ours" ? i.post.id : `tag:${i.tag.id}`;

/** The Review kinds an agent's reply on X waits as. */
const REPLY_KINDS: readonly string[] = ["x_dm", "x_reply"];

/** Monday of the week that holds this instant, at midnight. */
function mondayOf(t: number): Date {
  const d = new Date(t);
  d.setHours(0, 0, 0, 0);
  d.setDate(d.getDate() - ((d.getDay() + 6) % 7));
  return d;
}

function sameDay(a: Date, b: Date): boolean {
  return (
    a.getFullYear() === b.getFullYear() &&
    a.getMonth() === b.getMonth() &&
    a.getDate() === b.getDate()
  );
}

export function Posts({
  connectionId,
  handle,
  canDecide,
  onReply,
}: {
  connectionId: string;
  /** The account's handle, without the at sign; null shows every post. */
  handle: string | null;
  canDecide: boolean;
  /** Opens this person's thread in the Inbox tab. */
  onReply: (contactId: string) => void;
}) {
  const x = useX();
  const toast = useToast();
  const { shortWhen } = useTimes();
  const [posts, setPosts] = useState<Post[] | undefined>(undefined);
  const [failure, setFailure] = useState<{ error: unknown } | null>(null);
  const [shown, setShown] = useState<Set<StatusGroup>>(new Set());
  const [needsOnly, setNeedsOnly] = useState(false);
  const [newest, setNewest] = useState(true);
  const [view, setView] = useState<View>("grid");
  const [week, setWeek] = useState(() => mondayOf(Date.now()));
  const [openId, setOpenId] = useState<string | null>(null);
  const [rejectFirst, setRejectFirst] = useState(false);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [source, setSource] = useState<Source>("all");
  const [tagged, setTagged] = useState<XTaggedPost[]>([]);
  const [draftFor, setDraftFor] = useState<ReadonlySet<string>>(new Set());
  const [openTagId, setOpenTagId] = useState<string | null>(null);

  useEffect(() => {
    let live = true;
    const now = Date.now();
    const from = new Date(now - SPAN_MS).toISOString();
    const to = new Date(now + SPAN_MS).toISOString();
    x.posts(connectionId, from, to)
      .then((found) => live && setPosts(found))
      .catch((error: unknown) => live && setFailure({ error }));
    return () => {
      live = false;
    };
  }, [connectionId]);

  // The posts that tag the account, and whose reply drafts wait. Neither is
  // needed for the account's own posts, so a failed read leaves them out.
  useEffect(() => {
    let live = true;
    x.tagged(connectionId)
      .then((found) => live && setTagged(found))
      .catch(() => undefined);
    x.drafts(connectionId)
      .then((waits) => {
        if (!live) return;
        const ids = waits
          .filter((a) => REPLY_KINDS.includes(a.kind) && a.contact_id)
          .map((a) => a.contact_id as string);
        setDraftFor(new Set(ids));
      })
      .catch(() => undefined);
    return () => {
      live = false;
    };
  }, [connectionId]);

  const mine = useMemo(
    () =>
      (posts ?? []).filter(
        (p) => !handle || p.handle.toLowerCase() === handle.toLowerCase(),
      ),
    [posts, handle],
  );
  const needCount = mine.filter(waiting).length;
  const rows = useMemo((): Item[] => {
    const ours: Item[] =
      source === "tagged"
        ? []
        : mine
            .filter((p) => {
              if (needsOnly) return waiting(p);
              return shown.size === 0 || shown.has(groupOf(p.status));
            })
            .map((post) => ({
              kind: "ours",
              post,
              at: Date.parse(timeOf(post) ?? "") || 0,
            }));
    // A status filter is about the account's own posts; tagged ones have none.
    const theirs: Item[] =
      source === "ours" || needsOnly || shown.size > 0
        ? []
        : tagged.map((tag) => ({
            kind: "tagged",
            tag,
            at: Date.parse(tag.posted_at) || 0,
          }));
    return [...ours, ...theirs].sort((a, b) =>
      newest ? b.at - a.at : a.at - b.at,
    );
  }, [mine, tagged, source, shown, needsOnly, newest]);
  const picked = mine.find((p) => p.id === openId) ?? null;
  const pickedTag = tagged.find((t) => t.id === openTagId) ?? null;

  const put = (next: Post): void =>
    setPosts((now) => now?.map((p) => (p.id === next.id ? next : p)));

  function open(p: Post, reject = false): void {
    setRejectFirst(reject);
    setOpenId(p.id);
  }

  async function quickApprove(p: Post): Promise<void> {
    if (!p.review_id) return;
    setBusyId(p.id);
    try {
      await x.approve(p.review_id);
      put({ ...p, status: "scheduled" });
      toast.success("Approved. It goes out at its time.");
    } catch (e) {
      toast.error(
        "That was not saved",
        e instanceof Error ? e.message : "Try it again.",
      );
    } finally {
      setBusyId(null);
    }
  }

  if (failure) {
    return (
      <ReadFailure error={failure.error} subject="Posts">
        Scheduled posts still go out.
      </ReadFailure>
    );
  }
  if (posts === undefined) {
    return (
      <div
        aria-busy="true"
        aria-label="Loading posts"
        className="flex flex-col gap-3"
      >
        <Skeleton className="h-9 w-96 rounded-full" />
        <div className="grid grid-cols-[repeat(auto-fill,minmax(280px,1fr))] gap-2.5">
          {[0, 1, 2].map((i) => (
            <Skeleton key={i} className="h-36 rounded-[14px]" />
          ))}
        </div>
      </div>
    );
  }

  return (
    <div className="flex flex-col gap-3">
      <div
        role="toolbar"
        aria-label="Posts"
        className="flex flex-wrap items-center gap-2"
      >
        <Segments
          className="h-9 [&>button]:px-3 [&>button]:text-[13px]"
          type="single"
          aria-label="Source"
          value={source}
          onValueChange={(v) => v && setSource(v as Source)}
        >
          <ToggleGroupItem value="all">All</ToggleGroupItem>
          <ToggleGroupItem value="ours">Ours</ToggleGroupItem>
          <ToggleGroupItem value="tagged">Tagged us</ToggleGroupItem>
        </Segments>
        <DropdownMenu>
          <DropdownMenuTrigger asChild>
            <Button variant="secondary" size="sm">
              <ListFilter data-icon="inline-start" />
              Filter
              {shown.size > 0 && (
                <span className="text-muted-foreground tabular-nums">
                  {shown.size}
                </span>
              )}
            </Button>
          </DropdownMenuTrigger>
          <DropdownMenuContent className="w-48">
            <DropdownMenuLabel>Status</DropdownMenuLabel>
            {GROUPS.map((g) => (
              <DropdownMenuCheckboxItem
                key={g.id}
                checked={shown.has(g.id)}
                onSelect={(e) => e.preventDefault()}
                onCheckedChange={(on) => {
                  setNeedsOnly(false);
                  setShown((now) => {
                    const next = new Set(now);
                    if (on) next.add(g.id);
                    else next.delete(g.id);
                    return next;
                  });
                }}
              >
                {g.label}
              </DropdownMenuCheckboxItem>
            ))}
          </DropdownMenuContent>
        </DropdownMenu>
        {needCount > 0 && (
          <Button
            variant="secondary"
            size="sm"
            aria-pressed={needsOnly}
            onClick={() => setNeedsOnly((v) => !v)}
            className={cn(
              "text-warning tabular-nums",
              needsOnly && "border-warning/40 bg-warning-soft",
            )}
          >
            {needCount} {needCount === 1 ? "needs" : "need"} review
          </Button>
        )}
        <DropdownMenu>
          <DropdownMenuTrigger asChild>
            <Button variant="secondary" size="sm">
              Sort: {newest ? "Newest first" : "Oldest first"}
            </Button>
          </DropdownMenuTrigger>
          <DropdownMenuContent className="w-44">
            <DropdownMenuLabel>Sort</DropdownMenuLabel>
            <DropdownMenuSeparator />
            <DropdownMenuRadioGroup
              value={newest ? "newest" : "oldest"}
              onValueChange={(v) => setNewest(v === "newest")}
            >
              <DropdownMenuRadioItem value="newest">
                Newest first
              </DropdownMenuRadioItem>
              <DropdownMenuRadioItem value="oldest">
                Oldest first
              </DropdownMenuRadioItem>
            </DropdownMenuRadioGroup>
          </DropdownMenuContent>
        </DropdownMenu>
        <Segments
          className="h-9 [&>button]:px-3 [&>button]:text-[13px]"
          type="single"
          aria-label="View"
          value={view}
          onValueChange={(v) => v && setView(v as View)}
        >
          <ToggleGroupItem value="grid">Grid</ToggleGroupItem>
          <ToggleGroupItem value="list">List</ToggleGroupItem>
          <ToggleGroupItem value="week">Week</ToggleGroupItem>
        </Segments>
      </div>

      {mine.length === 0 && tagged.length === 0 ? (
        <Empty className="rounded-[22px] border border-border">
          <EmptyHeader>
            <EmptyMedia variant="icon">
              <Megaphone />
            </EmptyMedia>
            <EmptyTitle>No posts yet</EmptyTitle>
            <EmptyDescription>
              An agent with a posting brief writes posts for this account. They
              show here, and the ones that need a person wait with Approve and
              Reject.
            </EmptyDescription>
          </EmptyHeader>
        </Empty>
      ) : view === "grid" ? (
        rows.length === 0 ? (
          <NoneShown />
        ) : (
          <div className="grid grid-cols-[repeat(auto-fill,minmax(280px,1fr))] gap-2.5">
            {rows.map((i) =>
              i.kind === "ours" ? (
                <PostCard
                  key={itemKey(i)}
                  post={i.post}
                  canDecide={canDecide}
                  busy={busyId === i.post.id}
                  onOpen={() => open(i.post)}
                  onApprove={() => void quickApprove(i.post)}
                  onReject={() => open(i.post, true)}
                />
              ) : (
                <TaggedCard
                  key={itemKey(i)}
                  tag={i.tag}
                  draftWaiting={draftFor.has(i.tag.contact_id)}
                  onOpen={() => setOpenTagId(i.tag.id)}
                  onReply={() => onReply(i.tag.contact_id)}
                />
              ),
            )}
          </div>
        )
      ) : view === "list" ? (
        rows.length === 0 ? (
          <NoneShown />
        ) : (
          <div className="overflow-hidden rounded-[14px] border border-border">
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Post</TableHead>
                  <TableHead className="w-40">Date</TableHead>
                  <TableHead className="w-32">Status</TableHead>
                  <TableHead className="w-36">By</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {rows.map((i) => (
                  <TableRow key={itemKey(i)}>
                    <TableCell className="max-w-0">
                      <button
                        type="button"
                        onClick={() =>
                          i.kind === "ours"
                            ? open(i.post)
                            : setOpenTagId(i.tag.id)
                        }
                        className="block w-full truncate text-left hover:underline focus-visible:underline focus-visible:outline-none"
                      >
                        {i.kind === "ours" ? i.post.body : i.tag.body}
                      </button>
                    </TableCell>
                    <TableCell className="text-muted-foreground tabular-nums">
                      {shortWhen(
                        i.kind === "ours" ? timeOf(i.post) : i.tag.posted_at,
                      )}
                    </TableCell>
                    <TableCell>
                      {i.kind === "ours" ? (
                        <StatusPill status={i.post.status} />
                      ) : (
                        <TaggedPill />
                      )}
                    </TableCell>
                    <TableCell className="truncate">
                      {i.kind === "ours" ? "AI" : `@${i.tag.handle}`}
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </div>
        )
      ) : (
        <Week
          week={week}
          onWeek={setWeek}
          items={rows}
          onOpen={(i) =>
            i.kind === "ours" ? open(i.post) : setOpenTagId(i.tag.id)
          }
        />
      )}

      <PostDialog
        post={picked}
        canDecide={canDecide}
        rejectFirst={rejectFirst}
        onClose={() => setOpenId(null)}
        onChanged={put}
      />
      <TaggedDialog
        tag={pickedTag}
        onClose={() => setOpenTagId(null)}
        onInbox={(t) => {
          setOpenTagId(null);
          onReply(t.contact_id);
        }}
      />
    </div>
  );
}

function NoneShown() {
  return (
    <p className="py-10 text-center text-[13px] text-muted-foreground">
      No posts match this filter.
    </p>
  );
}

function Thumb({ post }: { post: Post }) {
  const src = useMediaSrc(post.media?.url);
  if (!post.media) return null;
  return (
    <span className="size-16 flex-none overflow-hidden rounded-[10px] bg-muted ring-1 ring-black/[.06]">
      {src ? (
        <img
          src={src}
          alt={post.media.name}
          className="size-full object-cover"
        />
      ) : null}
    </span>
  );
}

function PostCard({
  post,
  canDecide,
  busy,
  onOpen,
  onApprove,
  onReject,
}: {
  post: Post;
  canDecide: boolean;
  busy: boolean;
  onOpen: () => void;
  onApprove: () => void;
  onReject: () => void;
}) {
  const { shortWhen } = useTimes();
  const asks = waiting(post) && canDecide && post.review_id !== null;
  const by = post.status === "posted" ? "Posted" : "AI";
  return (
    <article
      aria-label={`Post, ${shortWhen(timeOf(post))}`}
      className={cn(
        "flex flex-col rounded-[14px] border bg-background transition-shadow hover:shadow-[0_1px_3px_rgb(29_29_31/0.08)]",
        waiting(post) ? "border-warning/30" : "border-border",
      )}
    >
      <div className="flex items-center gap-1.5 px-3 pt-2.5 text-[12px] text-muted-foreground">
        <span aria-hidden="true" className="font-bold text-foreground">
          X
        </span>
        <span className="min-w-0 flex-1 truncate tabular-nums">
          {shortWhen(timeOf(post))} · {by}
        </span>
      </div>
      <button
        type="button"
        onClick={onOpen}
        aria-label={`Open post: ${post.body.slice(0, 60)}`}
        className="flex flex-1 gap-2.5 px-3 pt-2 pb-2.5 text-left outline-none focus-visible:ring-2 focus-visible:ring-ring/40 focus-visible:ring-inset"
      >
        {post.body ? (
          <span className="line-clamp-3 min-w-0 flex-1 self-start text-[13px] leading-snug">
            {post.body}
          </span>
        ) : (
          <span className="min-w-0 flex-1 self-start text-[13px] leading-snug text-muted-foreground">
            {post.problem ?? "Nothing was written for this time."}
          </span>
        )}
        <Thumb post={post} />
      </button>
      <div className="flex items-center gap-1.5 border-t border-border px-3 py-2">
        <Badge
          variant="outline"
          className="max-w-32 truncate rounded-md font-normal"
        >
          AI
        </Badge>
        <div className="flex-1" />
        {asks ? (
          <>
            <Button
              variant="secondary"
              size="xs"
              disabled={busy}
              onClick={onReject}
            >
              Reject
            </Button>
            <Button size="xs" disabled={busy} onClick={onApprove}>
              Approve
            </Button>
          </>
        ) : (
          <StatusPill status={post.status} />
        )}
      </div>
    </article>
  );
}

function Week({
  week,
  onWeek,
  items,
  onOpen,
}: {
  week: Date;
  onWeek: (d: Date) => void;
  items: Item[];
  onOpen: (i: Item) => void;
}) {
  const { zoned, clock } = useTimes();
  const days = Array.from(
    { length: 7 },
    (_, i) => new Date(week.getTime() + i * DAY_MS),
  );
  const today = new Date();
  const range = `${days[0]!.toLocaleDateString([], zoned({ month: "short", day: "numeric" }))} to ${days[6]!.toLocaleDateString([], zoned({ month: "short", day: "numeric" }))}`;
  return (
    <section aria-label="Week" className="flex flex-col gap-2">
      <div className="flex items-center gap-1">
        <h3 className="mr-auto text-[15px] font-semibold tabular-nums">
          {range}
        </h3>
        <Button
          variant="ghost"
          size="icon-sm"
          aria-label="Previous week"
          onClick={() => onWeek(new Date(week.getTime() - 7 * DAY_MS))}
        >
          <ChevronLeft />
        </Button>
        <Button
          variant="secondary"
          size="sm"
          onClick={() => onWeek(mondayOf(Date.now()))}
        >
          This week
        </Button>
        <Button
          variant="ghost"
          size="icon-sm"
          aria-label="Next week"
          onClick={() => onWeek(new Date(week.getTime() + 7 * DAY_MS))}
        >
          <ChevronRight />
        </Button>
      </div>
      <div className="grid grid-cols-1 overflow-hidden rounded-[14px] border border-border md:grid-cols-7">
        {days.map((d) => {
          const on = items
            .filter((i) => i.at > 0 && sameDay(new Date(i.at), d))
            .sort((a, b) => a.at - b.at);
          const label = d.toLocaleDateString(
            [],
            zoned({ weekday: "short", day: "numeric" }),
          );
          return (
            <div
              key={d.toISOString()}
              role="group"
              aria-label={label}
              className="flex min-h-40 min-w-0 flex-col gap-1.5 border-b border-border p-2 last:border-b-0 md:border-r md:border-b-0 md:last:border-r-0"
            >
              <span
                className={cn(
                  "text-[12px] text-muted-foreground tabular-nums",
                  sameDay(d, today) && "font-semibold text-primary",
                )}
              >
                {label}
              </span>
              {on.map((i) => (
                <button
                  key={itemKey(i)}
                  type="button"
                  onClick={() => onOpen(i)}
                  className={cn(
                    "flex flex-col gap-0.5 rounded-[10px] border bg-background px-2 py-1.5 text-left hover:bg-muted focus-visible:ring-2 focus-visible:ring-ring/40 focus-visible:outline-none",
                    i.kind === "ours" && waiting(i.post)
                      ? "border-warning/30"
                      : "border-border",
                  )}
                >
                  <span className="text-[11.5px] text-muted-foreground tabular-nums">
                    {clock(new Date(i.at).toISOString())}
                    {i.kind === "tagged" ? ` · @${i.tag.handle}` : ""}
                  </span>
                  <span className="line-clamp-2 text-[12px] leading-snug">
                    {i.kind === "ours" ? i.post.body : i.tag.body}
                  </span>
                  {i.kind === "ours" ? (
                    <StatusPill status={i.post.status} />
                  ) : (
                    <TaggedPill />
                  )}
                </button>
              ))}
            </div>
          );
        })}
      </div>
    </section>
  );
}
