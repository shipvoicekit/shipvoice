import { useToast, ReadFailure } from "@shipvoice/sdk-ui";
import {
  Segments,
  Avatar,
  AvatarFallback,
  AvatarImage,
  Button,
  Empty,
  EmptyDescription,
  EmptyHeader,
  EmptyMedia,
  EmptyTitle,
  InputGroup,
  InputGroupAddon,
  InputGroupButton,
  InputGroupInput,
  Textarea,
  ToggleGroupItem,
  Skeleton,
  cn,
} from "@shipvoice/sdk-ui/kit";
import {
  ArrowUp,
  ExternalLink,
  Globe,
  Lock,
  MessagesSquare,
  Search,
} from "lucide-react";
import { useEffect, useState } from "react";

import type { XDraft, XThread } from "./host.js";
import { initials, useTimes, useX, waiting } from "./parts.js";
import { Posts } from "./posts.js";

type Show = "all" | "waiting" | "dms" | "mentions";

/** The Review kinds an X conversation's replies are decided as. */
const KINDS = ["x_dm", "x_reply"] as const;

const isDm = (t: XThread): boolean => t.kind === "dm";

/** One row per conversation: a person's DM and their public thread are two. */
const keyOf = (t: XThread): string => t.id;

/** Lock and DM, or globe and Public: who can see the conversation. */
function Reach({ dm, className }: { dm: boolean; className?: string }) {
  const Icon = dm ? Lock : Globe;
  return (
    <span className={cn("inline-flex flex-none items-center gap-1", className)}>
      <Icon aria-hidden="true" className="size-3" />
      {dm ? "DM" : "Public"}
    </span>
  );
}

const DAY_MS = 24 * 60 * 60 * 1000;

/** A day's line, and a row's time: the hour today, else the date. */
function useDays() {
  const { zoned, clock } = useTimes();
  return {
    dayLabel: (at: string): string =>
      new Date(at).toLocaleDateString(
        [],
        zoned({ weekday: "short", month: "short", day: "numeric" }),
      ),
    rowTime: (at: string): string => {
      const t = Date.parse(at);
      return Date.now() - t < DAY_MS &&
        new Date(t).getDate() === new Date().getDate()
        ? clock(at)
        : new Date(t).toLocaleDateString(
            [],
            zoned({ month: "short", day: "numeric" }),
          );
    },
  };
}

function nameOf(t: XThread): string {
  return t.name ?? `@${t.handle}`;
}

export function PeopleInbox({
  connectionId,
  canAnswer,
  openFirst = null,
  onNotSent,
}: {
  connectionId: string;
  /** Whoever answers in the project decides drafts and writes. */
  canAnswer: boolean;
  /** The person to open first, as a tagged post's Reply asks. */
  openFirst?: string | null;
  /** X refused a message: the account's own state may have changed with it. */
  onNotSent?: () => void;
}) {
  const x = useX();
  const { rowTime } = useDays();
  const [threads, setThreads] = useState<XThread[] | undefined>(undefined);
  const [drafts, setDrafts] = useState<XDraft[]>([]);
  const [failure, setFailure] = useState<{ error: unknown } | null>(null);
  const [pill, setPill] = useState<Show>("all");
  const [query, setQuery] = useState("");
  const [openId, setOpenId] = useState<string | null>(null);

  useEffect(() => {
    let live = true;
    Promise.all([x.threads(connectionId), x.drafts(connectionId)])
      .then(([found, waiting]) => {
        if (!live) return;
        setThreads(found);
        setDrafts(
          waiting.filter((a) => (KINDS as readonly string[]).includes(a.kind)),
        );
        // A tagged post's Reply opens that person's public thread first.
        const theirs = found.filter((t) => t.contact_id === openFirst);
        const asked = theirs.find((t) => !isDm(t)) ?? theirs[0];
        const first = asked ?? found[0];
        setOpenId((id) => id ?? (first ? keyOf(first) : null));
      })
      .catch((error: unknown) => live && setFailure({ error }));
    return () => {
      live = false;
    };
  }, [connectionId, openFirst]);

  const draftFor = (t: XThread): XDraft | undefined =>
    drafts.find((d) => d.thread_id === t.id);
  const waitingOn = (t: XThread): boolean =>
    draftFor(t) !== undefined || t.messages.at(-1)?.direction === "in";

  const all = threads ?? [];
  const counts = {
    waiting: all.filter(waitingOn).length,
    dms: all.filter((t) => t.kind === "dm").length,
    mentions: all.filter((t) => t.kind !== "dm").length,
  };
  const q = query.trim().toLowerCase();
  const rows = all.filter((t) => {
    if (pill === "waiting" && !waitingOn(t)) return false;
    if (pill === "dms" && t.kind !== "dm") return false;
    if (pill === "mentions" && t.kind === "dm") return false;
    return !q || `${t.name ?? ""} ${t.handle}`.toLowerCase().includes(q);
  });
  const open = all.find((t) => keyOf(t) === openId) ?? null;

  if (failure) {
    return (
      <ReadFailure error={failure.error} subject="the X Inbox">
        AI keeps drafting replies on X.
      </ReadFailure>
    );
  }

  return (
    <div className="flex min-h-[640px] flex-col overflow-hidden rounded-[22px] border border-border bg-background md:flex-row">
      <aside
        aria-label="People on X"
        className="flex flex-col gap-2.5 border-b border-border px-2 py-3 md:w-[300px] md:flex-none md:border-r md:border-b-0"
      >
        <p className="px-2 text-[12px] leading-snug text-muted-foreground">
          AI drafts each reply and direct message. A person sends it.
        </p>
        <div className="flex items-baseline gap-1.5 px-2 pt-1">
          <h3 className="text-[17px] font-semibold">People</h3>
          <span className="text-[14px] text-muted-foreground tabular-nums">
            {all.length}
          </span>
        </div>
        <InputGroup className="mx-2 w-auto rounded-full">
          <InputGroupAddon>
            <Search />
          </InputGroupAddon>
          <InputGroupInput
            aria-label="Search people"
            placeholder="Search people"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
          />
        </InputGroup>
        <Segments
          className="mx-2 bg-transparent p-0 [&>button]:rounded-full [&>button]:px-2.5 [&>button[data-state=on]]:bg-muted [&>button[data-state=on]]:shadow-none"
          type="single"
          aria-label="Show"
          value={pill}
          onValueChange={(v) => v && setPill(v as Show)}
        >
          <ToggleGroupItem value="all">All</ToggleGroupItem>
          <ToggleGroupItem value="waiting" className="gap-1 tabular-nums">
            Waiting {counts.waiting}
          </ToggleGroupItem>
          <ToggleGroupItem value="dms" className="gap-1 tabular-nums">
            DMs {counts.dms}
          </ToggleGroupItem>
          <ToggleGroupItem value="mentions" className="gap-1 tabular-nums">
            Mentions {counts.mentions}
          </ToggleGroupItem>
        </Segments>
        {threads === undefined ? (
          <div
            aria-busy="true"
            aria-label="Loading people"
            className="flex flex-col gap-2 px-2"
          >
            {[0, 1, 2].map((i) => (
              <Skeleton key={i} className="h-12 rounded-[12px]" />
            ))}
          </div>
        ) : rows.length === 0 ? (
          <p className="px-3 py-6 text-[13px] text-muted-foreground">
            {all.length === 0
              ? "Nobody has written to this account yet."
              : "Nobody matches."}
          </p>
        ) : (
          <ul className="flex max-h-[520px] flex-col gap-0.5 overflow-y-auto md:max-h-none">
            {rows.map((t) => {
              const dot = draftFor(t) !== undefined;
              const last = t.messages.at(-1);
              return (
                <li key={keyOf(t)}>
                  <button
                    type="button"
                    aria-current={keyOf(t) === openId ? "true" : undefined}
                    onClick={() => setOpenId(keyOf(t))}
                    className={cn(
                      "flex w-full items-center gap-3 rounded-[12px] p-2.5 text-left hover:bg-muted/60 focus-visible:ring-2 focus-visible:ring-ring/40 focus-visible:outline-none",
                      keyOf(t) === openId && "bg-muted hover:bg-muted",
                    )}
                  >
                    <Avatar className="size-9 flex-none">
                      {t.avatar ? <AvatarImage src={t.avatar} alt="" /> : null}
                      <AvatarFallback className="bg-background text-[12px] ring-1 ring-border">
                        {initials(nameOf(t))}
                      </AvatarFallback>
                    </Avatar>
                    <span className="flex min-w-0 flex-1 flex-col gap-0.5">
                      <span className="flex items-baseline gap-1.5">
                        <span className="min-w-0 flex-1 truncate text-[14px] font-medium">
                          {nameOf(t)}
                        </span>
                        <span className="text-[12px] text-muted-foreground tabular-nums">
                          {rowTime(last?.at ?? t.last_at)}
                        </span>
                      </span>
                      <span className="flex items-center gap-1.5">
                        <Reach
                          dm={isDm(t)}
                          className="text-[12px] font-medium text-muted-foreground"
                        />
                        <span className="min-w-0 flex-1 truncate text-[13px] text-muted-foreground">
                          {last?.body ?? t.about?.body ?? ""}
                        </span>
                        {dot && (
                          <span
                            role="img"
                            aria-label="Draft waiting"
                            className="size-2 flex-none rounded-full bg-primary"
                          />
                        )}
                      </span>
                    </span>
                  </button>
                </li>
              );
            })}
          </ul>
        )}
      </aside>

      {open ? (
        <Conversation
          key={keyOf(open)}
          connectionId={connectionId}
          thread={open}
          draft={draftFor(open) ?? null}
          canAnswer={canAnswer}
          onThread={(next) =>
            setThreads((now) =>
              now?.map((t) => (keyOf(t) === keyOf(next) ? next : t)),
            )
          }
          onDecided={(id) => setDrafts((now) => now.filter((d) => d.id !== id))}
          onNotSent={onNotSent}
        />
      ) : (
        <Empty className="flex-1">
          <EmptyHeader>
            <EmptyMedia variant="icon">
              <MessagesSquare />
            </EmptyMedia>
            <EmptyTitle>
              {threads === undefined ? "Reading" : "No conversation open"}
            </EmptyTitle>
            <EmptyDescription>
              Direct messages, mentions and replies to this account show here.
            </EmptyDescription>
          </EmptyHeader>
        </Empty>
      )}
    </div>
  );
}

function Conversation({
  connectionId,
  thread,
  draft,
  canAnswer,
  onThread,
  onDecided,
  onNotSent,
}: {
  connectionId: string;
  thread: XThread;
  draft: XDraft | null;
  canAnswer: boolean;
  onThread: (next: XThread) => void;
  onDecided: (reviewId: string) => void;
  onNotSent?: () => void;
}) {
  const x = useX();
  const toast = useToast();
  const { dayLabel } = useDays();
  const [reply, setReply] = useState("");
  const [sending, setSending] = useState(false);
  const dm = isDm(thread);
  const about = dm ? null : (thread.about ?? null);

  // Messages with a date line before each new day. The post a public thread
  // sits under shows once, quoted at the top, not again as a message.
  const lines: ({ day: string } | { msg: XThread["messages"][number] })[] = [];
  let day = "";
  for (const m of thread.messages) {
    if (about && m.id === about.id) continue;
    const d = dayLabel(m.at);
    if (d !== day) {
      lines.push({ day: `${d} · ${dm ? "DM" : "Public on X"}` });
      day = d;
    }
    lines.push({ msg: m });
  }

  async function send(): Promise<void> {
    const body = reply.trim();
    if (!body || sending) return;
    setSending(true);
    try {
      const sent = await x.send(connectionId, thread.id, body);
      if (sent.thread) onThread(sent.thread);
      setReply("");
      if (!sent.sent) {
        toast.error("Not sent", sent.reason ?? "X did not take it.");
        onNotSent?.();
      }
    } catch (e) {
      toast.error(
        "Not sent",
        e instanceof Error ? e.message : "Try it again in a moment.",
      );
    } finally {
      setSending(false);
    }
  }

  return (
    <section
      aria-label={`Conversation with ${nameOf(thread)}`}
      className="flex min-w-0 flex-1 flex-col"
    >
      <header className="flex items-center gap-3 border-b border-border px-6 py-3.5">
        <Avatar className="size-9">
          {thread.avatar ? <AvatarImage src={thread.avatar} alt="" /> : null}
          <AvatarFallback className="bg-background text-[12px] ring-1 ring-border">
            {initials(nameOf(thread))}
          </AvatarFallback>
        </Avatar>
        <div className="flex min-w-0 flex-col">
          <h3 className="truncate text-[15px] font-semibold">
            {nameOf(thread)}
          </h3>
          {thread.name ? (
            <a
              href={`https://x.com/${encodeURIComponent(thread.handle)}`}
              target="_blank"
              rel="noreferrer"
              className="truncate text-[13px] text-muted-foreground hover:underline"
            >
              @{thread.handle}
            </a>
          ) : null}
        </div>
      </header>

      <div className="flex flex-1 flex-col gap-2.5 overflow-y-auto px-4 py-6 md:px-16 lg:px-24">
        {about && <QuotedPost post={about} />}
        {lines.map((l, i) =>
          "day" in l ? (
            <p
              key={`d${i}`}
              className="self-center text-[12px] text-muted-foreground"
            >
              {l.day}
            </p>
          ) : (
            <div
              key={l.msg.id}
              className={cn(
                "flex max-w-[70%] flex-col gap-1",
                l.msg.direction === "in" ? "self-start" : "self-end items-end",
              )}
            >
              <div
                className={cn(
                  "rounded-[18px] px-3.5 py-2.5 text-[14px] leading-relaxed whitespace-pre-line",
                  l.msg.direction === "in"
                    ? "bg-muted"
                    : "border border-border bg-background",
                )}
              >
                <span className="sr-only">
                  {l.msg.direction === "in" ? `${nameOf(thread)}: ` : "You: "}
                </span>
                {l.msg.body}
              </div>
              {l.msg.problem ? (
                <span className="px-1 text-[11.5px] text-destructive">
                  Not sent: {l.msg.problem}
                </span>
              ) : null}
              {l.msg.direction === "out" && !dm && !l.msg.problem && (
                <span className="inline-flex items-center gap-1 px-1 text-[11.5px] text-muted-foreground">
                  <Globe aria-hidden="true" className="size-3" />
                  Public reply on X
                </span>
              )}
            </div>
          ),
        )}
        {draft && (
          <DraftCard
            draft={draft}
            canAnswer={canAnswer}
            onSent={(body, at) => {
              onThread({
                ...thread,
                messages: [
                  ...thread.messages,
                  {
                    id: `sent-${draft.id}`,
                    at,
                    direction: "out",
                    body,
                    by: draft.agent_name ?? "AI",
                  },
                ],
              });
              onDecided(draft.id);
            }}
            onRejected={() => onDecided(draft.id)}
          />
        )}
      </div>

      <form
        className="border-t border-border px-4 py-3 md:px-6"
        onSubmit={(e) => {
          e.preventDefault();
          void send();
        }}
      >
        <InputGroup className="h-11 rounded-full pl-1">
          <InputGroupAddon>
            <span className="inline-flex items-center gap-1 rounded-full bg-muted px-2.5 py-1 text-[12.5px] font-medium text-foreground">
              {dm ? (
                <Lock aria-hidden="true" className="size-3" />
              ) : (
                <Globe aria-hidden="true" className="size-3" />
              )}
              {dm ? "DM" : "Public reply"}
            </span>
          </InputGroupAddon>
          <InputGroupInput
            aria-label={`Write a reply to ${nameOf(thread)}`}
            aria-describedby={dm ? undefined : "x-public-note"}
            placeholder={dm ? "Write a DM" : "Write a public reply"}
            value={reply}
            onChange={(e) => setReply(e.target.value)}
            disabled={!canAnswer || sending}
          />
          <InputGroupAddon align="inline-end">
            <InputGroupButton
              type="submit"
              size="icon-xs"
              aria-label="Send reply"
              disabled={!canAnswer || sending || !reply.trim()}
              className="size-7 rounded-full bg-primary text-primary-foreground hover:bg-primary/90 disabled:bg-muted disabled:text-muted-foreground"
            >
              <ArrowUp />
            </InputGroupButton>
          </InputGroupAddon>
        </InputGroup>
        {!dm && (
          <p
            id="x-public-note"
            className="px-4 pt-1.5 text-[12px] text-muted-foreground"
          >
            Posts under {about?.ours ? "our post" : "their post"} on X, where
            everyone can see it.
          </p>
        )}
      </form>
    </section>
  );
}

/**
 * The post a public thread sits under, at its top: their post that tagged
 * the account, or ours they replied to, with who wrote it, when, and a link
 * to it on X.
 */
function QuotedPost({ post }: { post: NonNullable<XThread["about"]> }) {
  const { rowTime } = useDays();
  const author = post.name ?? `@${post.handle}`;
  return (
    <figure
      aria-label={
        post.ours ? "Our post they replied to" : "Their post that tagged us"
      }
      className="mb-2 flex flex-col gap-1.5 self-stretch rounded-[14px] border border-border bg-background px-4 py-3"
    >
      <figcaption className="flex items-center gap-1.5 text-[12px] text-muted-foreground">
        <span className="font-medium text-foreground">
          {post.ours ? "Our post" : author}
        </span>
        {post.ours ? <span>@{post.handle}</span> : null}
        <span className="tabular-nums">· {rowTime(post.posted_at)}</span>
        {!post.ours && <span>· tagged us</span>}
      </figcaption>
      <blockquote className="line-clamp-4 text-[13.5px] leading-snug">
        {post.body}
      </blockquote>
      {post.url ? (
        <a
          href={post.url}
          target="_blank"
          rel="noreferrer"
          className="inline-flex items-center gap-1 self-start text-[12.5px] font-medium text-primary hover:underline"
        >
          View post on X
          <ExternalLink aria-hidden="true" className="size-3" />
        </a>
      ) : null}
    </figure>
  );
}

function DraftCard({
  draft,
  canAnswer,
  onSent,
  onRejected,
}: {
  draft: XDraft;
  canAnswer: boolean;
  onSent: (body: string, at: string) => void;
  onRejected: () => void;
}) {
  const x = useX();
  const toast = useToast();
  const [editing, setEditing] = useState(false);
  const [text, setText] = useState(draft.proposed);
  const [rejecting, setRejecting] = useState(false);
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const edited = text.trim() !== draft.proposed.trim();

  async function send(): Promise<void> {
    setBusy(true);
    try {
      const done = await x.approve(draft.id, edited ? text.trim() : undefined);
      onSent(
        done.final_body ?? text.trim(),
        done.decided_at ?? new Date().toISOString(),
      );
      toast.success(
        done.status === "failed"
          ? "Approved, but X did not take it."
          : "Sent on X.",
      );
    } catch (e) {
      toast.error("Not sent", e instanceof Error ? e.message : "Try it again.");
      setBusy(false);
    }
  }

  async function reject(): Promise<void> {
    setBusy(true);
    try {
      await x.reject(draft.id, reason.trim());
      onRejected();
      toast.success("Nothing was sent. AI writes again with your reason.");
    } catch (e) {
      toast.error(
        "That was not saved",
        e instanceof Error ? e.message : "Try it again.",
      );
      setBusy(false);
    }
  }

  return (
    <div
      role="group"
      aria-label="AI draft"
      className="flex max-w-[70%] flex-col items-end gap-1.5 self-end"
    >
      {editing ? (
        <Textarea
          aria-label="Draft reply"
          autoFocus
          rows={3}
          value={text}
          onChange={(e) => setText(e.target.value)}
          disabled={busy}
          className="min-w-72 rounded-[18px] border-dashed border-warning bg-warning-soft text-[14px]"
        />
      ) : (
        <div className="rounded-[18px] border border-dashed border-warning bg-warning-soft px-3.5 py-2.5 text-[14px] leading-relaxed whitespace-pre-line">
          {text}
        </div>
      )}
      {rejecting ? (
        <div className="flex w-full min-w-72 flex-col items-end gap-1.5">
          <Textarea
            aria-label="Why not send it"
            placeholder="Why not send it"
            autoFocus
            rows={2}
            value={reason}
            onChange={(e) => setReason(e.target.value)}
            disabled={busy}
            className="rounded-[14px] text-[13px]"
          />
          <div className="flex gap-1.5">
            <Button
              variant="ghost"
              size="xs"
              disabled={busy}
              onClick={() => setRejecting(false)}
            >
              Cancel
            </Button>
            <Button
              variant="destructive"
              size="xs"
              disabled={busy || !reason.trim()}
              onClick={() => void reject()}
            >
              Reject and send nothing
            </Button>
          </div>
        </div>
      ) : (
        <div className="flex flex-wrap items-center justify-end gap-1.5">
          <span className="text-[12px] text-warning">
            AI draft, waits for you
          </span>
          {canAnswer && (
            <>
              <Button
                variant="secondary"
                size="xs"
                disabled={busy}
                onClick={() => setEditing((v) => !v)}
              >
                {editing ? "Done" : "Edit"}
              </Button>
              <Button
                variant="secondary"
                size="xs"
                disabled={busy}
                onClick={() => setRejecting(true)}
              >
                Reject
              </Button>
              <Button
                size="xs"
                disabled={busy || !text.trim()}
                onClick={() => void send()}
              >
                {edited ? "Send my edit" : "Send"}
              </Button>
            </>
          )}
        </div>
      )}
    </div>
  );
}
