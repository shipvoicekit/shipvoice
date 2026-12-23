import {
  Avatar,
  AvatarFallback,
  AvatarImage,
  Button,
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@shipvoice/sdk-ui/kit";
import { ExternalLink, MessageCircle } from "lucide-react";

import type { XTaggedPost } from "./host.js";
import { initials, Pill, useTimes, waiting } from "./parts.js";

const who = (t: XTaggedPost): string => t.name ?? `@${t.handle}`;

export function TaggedPill() {
  return <Pill tone="secondary">Tagged</Pill>;
}

function Person({ tag, size }: { tag: XTaggedPost; size: "sm" | "lg" }) {
  return (
    <Avatar className={size === "sm" ? "size-6" : "size-10"}>
      {tag.avatar ? <AvatarImage src={tag.avatar} alt="" /> : null}
      <AvatarFallback className={size === "sm" ? "text-[10px]" : "text-[13px]"}>
        {initials(tag.name ?? tag.handle)}
      </AvatarFallback>
    </Avatar>
  );
}

/** What the card's footer offers: Reply, or the waiting draft in its place. */
function ReplyOrDraft({
  draftWaiting,
  onReply,
}: {
  draftWaiting: boolean;
  onReply: () => void;
}) {
  return draftWaiting ? (
    <Button
      variant="secondary"
      size="xs"
      onClick={onReply}
      className="border-warning/40 bg-warning-soft text-warning"
    >
      Draft waiting
    </Button>
  ) : (
    <Button variant="secondary" size="xs" onClick={onReply}>
      <MessageCircle data-icon="inline-start" />
      Reply
    </Button>
  );
}

export function TaggedCard({
  tag,
  draftWaiting,
  onOpen,
  onReply,
}: {
  tag: XTaggedPost;
  draftWaiting: boolean;
  onOpen: () => void;
  onReply: () => void;
}) {
  const { shortWhen } = useTimes();
  return (
    <article
      aria-label={`Tagged post by ${who(tag)}, ${shortWhen(tag.posted_at)}`}
      className="flex flex-col rounded-[14px] border border-border bg-background transition-shadow hover:shadow-[0_1px_3px_rgb(29_29_31/0.08)]"
    >
      <div className="flex items-center gap-2 px-3 pt-2.5 text-[12px] text-muted-foreground">
        <Person tag={tag} size="sm" />
        <span className="min-w-0 flex-1 truncate">
          {tag.name ? (
            <span className="font-medium text-foreground">{tag.name} </span>
          ) : null}
          <span
            className={tag.name ? undefined : "font-medium text-foreground"}
          >
            @{tag.handle}
          </span>
          <span className="tabular-nums"> · {shortWhen(tag.posted_at)}</span>
        </span>
      </div>
      <button
        type="button"
        onClick={onOpen}
        aria-label={`Open tagged post: ${tag.body.slice(0, 60)}`}
        className="flex flex-1 gap-2.5 px-3 pt-2 pb-2.5 text-left outline-none focus-visible:ring-2 focus-visible:ring-ring/40 focus-visible:ring-inset"
      >
        <span className="line-clamp-3 min-w-0 flex-1 self-start text-[13px] leading-snug">
          {tag.body}
        </span>
        {tag.image ? (
          <span className="size-16 flex-none overflow-hidden rounded-[10px] bg-muted ring-1 ring-black/[.06]">
            <img
              src={tag.image.url}
              alt={tag.image.alt ?? ""}
              className="size-full object-cover"
            />
          </span>
        ) : null}
      </button>
      <div className="flex items-center gap-1.5 border-t border-border px-3 py-2">
        <TaggedPill />
        <div className="flex-1" />
        <ReplyOrDraft draftWaiting={draftWaiting} onReply={onReply} />
      </div>
    </article>
  );
}

export function TaggedDialog({
  tag,
  onClose,
  onInbox,
}: {
  tag: XTaggedPost | null;
  onClose: () => void;
  onInbox: (t: XTaggedPost) => void;
}) {
  const { shortWhen } = useTimes();
  return (
    <Dialog open={tag !== null} onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="gap-4 rounded-[22px] sm:max-w-[560px]">
        {tag && (
          <>
            <DialogHeader className="flex-row items-center gap-3 space-y-0 pr-8 text-left">
              <Person tag={tag} size="lg" />
              <div className="min-w-0 flex-1">
                <DialogTitle className="truncate text-[15px]">
                  {who(tag)}
                </DialogTitle>
                <DialogDescription className="truncate tabular-nums">
                  {tag.name ? `@${tag.handle} · ` : ""}
                  {shortWhen(tag.posted_at)} · Tagged us
                </DialogDescription>
              </div>
              <TaggedPill />
            </DialogHeader>
            <p className="text-[15px] leading-relaxed whitespace-pre-wrap">
              {tag.body}
            </p>
            {tag.image ? (
              <img
                src={tag.image.url}
                alt={tag.image.alt ?? ""}
                className="max-h-80 w-full rounded-[14px] object-cover ring-1 ring-black/[.06]"
              />
            ) : null}
            <DialogFooter className="border-t border-border pt-4">
              {tag.url ? (
                <Button variant="secondary" asChild>
                  <a href={tag.url} target="_blank" rel="noreferrer">
                    View on X
                    <ExternalLink data-icon="inline-end" />
                  </a>
                </Button>
              ) : null}
              <Button onClick={() => onInbox(tag)}>Open in Inbox</Button>
            </DialogFooter>
          </>
        )}
      </DialogContent>
    </Dialog>
  );
}
