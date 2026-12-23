import { type Media, useToast, useHostActions } from "@shipvoice/sdk-ui";
import {
  Avatar,
  AvatarFallback,
  Button,
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  Field,
  FieldDescription,
  FieldLabel,
  Textarea,
  Badge,
  Skeleton,
} from "@shipvoice/sdk-ui/kit";
import { ImagePlus } from "lucide-react";
import { useState } from "react";

import type { Post } from "./host.js";
import {
  initials,
  StatusPill,
  timeOf,
  useTimes,
  useX,
  waiting,
  useMediaSrc,
} from "./parts.js";

/** X counts up to 280 characters in a post. */
const LIMIT = 280;

export function PostDialog({
  post,
  canDecide,
  rejectFirst,
  onClose,
  onChanged,
}: {
  post: Post | null;
  /** Whoever decides in Review may approve, reject, edit and take off. */
  canDecide: boolean;
  /** Opened from a card's Reject: the reason is asked for at once. */
  rejectFirst: boolean;
  onClose: () => void;
  onChanged: (next: Post) => void;
}) {
  return (
    <Dialog open={post !== null} onOpenChange={(o) => !o && onClose()}>
      {post && (
        <Body
          key={post.id}
          post={post}
          canDecide={canDecide}
          rejectFirst={rejectFirst}
          onClose={onClose}
          onChanged={onChanged}
        />
      )}
    </Dialog>
  );
}

function Body({
  post,
  canDecide,
  rejectFirst,
  onClose,
  onChanged,
}: {
  post: Post;
  canDecide: boolean;
  rejectFirst: boolean;
  onClose: () => void;
  onChanged: (next: Post) => void;
}) {
  const x = useX();
  const { media } = useHostActions();
  const toast = useToast();
  const { shortWhen } = useTimes();
  const open = waiting(post) && canDecide && post.review_id !== null;
  const [text, setText] = useState(post.body);
  const [rejecting, setRejecting] = useState(rejectFirst && open);
  const [reason, setReason] = useState("");
  const [picking, setPicking] = useState(false);
  const [busy, setBusy] = useState(false);
  const edited = text.trim() !== post.body.trim();
  const tooLong = text.length > LIMIT;

  async function run(work: () => Promise<Post>, done: string): Promise<void> {
    setBusy(true);
    try {
      onChanged(await work());
      toast.success(done);
      onClose();
    } catch (e) {
      toast.error(
        "That was not saved",
        e instanceof Error ? e.message : "Try it again.",
      );
      setBusy(false);
    }
  }

  const approve = (): Promise<void> =>
    run(async () => {
      await x.approve(post.review_id ?? "", edited ? text.trim() : undefined);
      return {
        ...post,
        body: edited ? text.trim() : post.body,
        status: "scheduled",
      };
    }, "Approved. It goes out at its time.");

  const reject = (): Promise<void> =>
    run(async () => {
      await x.reject(post.review_id ?? "", reason.trim());
      return { ...post, status: "rejected", problem: reason.trim() };
    }, "Rejected. The agent keeps your reason as a lesson.");

  const takeOff = (): Promise<void> =>
    run(() => x.takeOff(post.id), "Taken off. It does not go out.");

  return (
    <DialogContent className="gap-4 rounded-[22px] sm:max-w-[560px]">
      <DialogHeader className="flex-row items-center gap-3 space-y-0 pr-8 text-left">
        <Avatar className="size-9">
          <AvatarFallback className="bg-foreground text-background">
            {initials(post.handle)}
          </AvatarFallback>
        </Avatar>
        <div className="flex min-w-0 flex-1 flex-col">
          <DialogTitle className="truncate text-[15px]">
            @{post.handle}
          </DialogTitle>
          <DialogDescription className="truncate text-[12.5px]">
            {shortWhen(timeOf(post))} · AI
          </DialogDescription>
        </div>
        <StatusPill status={post.status} />
      </DialogHeader>

      {open ? (
        <Field data-invalid={tooLong || undefined}>
          <FieldLabel htmlFor="x-post-text">Post</FieldLabel>
          <Textarea
            id="x-post-text"
            rows={5}
            value={text}
            onChange={(e) => setText(e.target.value)}
            disabled={busy}
            aria-invalid={tooLong || undefined}
            className="rounded-[14px] text-[14px] leading-relaxed"
          />
          <FieldDescription>
            {edited
              ? "Your edit goes out instead, and the agent keeps it as a lesson."
              : "Edit the words here before you approve."}
          </FieldDescription>
        </Field>
      ) : (
        <p className="text-[15px] leading-relaxed whitespace-pre-line">
          {post.body}
        </p>
      )}

      {post.media && <PostImage media={post.media} />}

      <div className="flex flex-wrap gap-x-4 gap-y-1 text-[12.5px] text-muted-foreground tabular-nums">
        <span className={tooLong ? "text-destructive" : undefined}>
          {(open ? text : post.body).length} / {LIMIT}
        </span>
      </div>
      {post.problem && (
        <p className="text-[13px] text-muted-foreground">{post.problem}</p>
      )}

      {rejecting && (
        <Field>
          <FieldLabel htmlFor="x-post-reason">Why not post it</FieldLabel>
          <Textarea
            id="x-post-reason"
            autoFocus
            rows={3}
            value={reason}
            onChange={(e) => setReason(e.target.value)}
            disabled={busy}
            className="rounded-[14px]"
          />
          <FieldDescription>
            The agent keeps this as a lesson and writes again.
          </FieldDescription>
        </Field>
      )}

      <DialogFooter className="gap-2 border-t border-border pt-4 sm:justify-end">
        {open && !rejecting && (
          <>
            {media && (
              <Button
                variant="ghost"
                disabled={busy}
                onClick={() => setPicking(true)}
              >
                <ImagePlus data-icon="inline-start" />
                {post.media ? "Change image" : "Add image"}
              </Button>
            )}
            <Button
              variant="secondary"
              disabled={busy}
              onClick={() => setRejecting(true)}
            >
              Reject
            </Button>
            <Button
              disabled={busy || !text.trim() || tooLong}
              onClick={() => void approve()}
            >
              {edited ? "Approve my edit" : "Approve"}
            </Button>
          </>
        )}
        {open && rejecting && (
          <>
            <Button
              variant="ghost"
              disabled={busy}
              onClick={() => setRejecting(false)}
            >
              Cancel
            </Button>
            <Button
              variant="destructive"
              disabled={busy || !reason.trim()}
              onClick={() => void reject()}
            >
              Reject and post nothing
            </Button>
          </>
        )}
        {post.status === "scheduled" && canDecide && (
          <Button
            variant="secondary"
            disabled={busy}
            onClick={() => void takeOff()}
          >
            Take off
          </Button>
        )}
        {post.status === "posted" && post.url && (
          <Button variant="secondary" asChild>
            <a href={post.url} target="_blank" rel="noreferrer">
              View on X
            </a>
          </Button>
        )}
      </DialogFooter>

      {media && (
        <media.Picker
          open={picking}
          onOpenChange={setPicking}
          current={post.media?.id ?? null}
          onPick={async (id) => {
            onChanged({ ...post, media: await x.setImage(post.id, id) });
            toast.success(
              id ? "The image goes out with the post." : "The image is off.",
            );
          }}
        />
      )}
    </DialogContent>
  );
}

/** The image a post carries, 16:9 as X's own card. */
function PostImage({ media }: { media: Media }) {
  const src = useMediaSrc(media.url);
  return (
    <div className="relative aspect-video overflow-hidden rounded-xl bg-muted ring-1 ring-border">
      {src ? (
        <img src={src} alt={media.name} className="size-full object-cover" />
      ) : (
        <Skeleton className="size-full rounded-none" />
      )}
      {media.kind === "gif" ? (
        <Badge variant="secondary" className="absolute bottom-2 left-2">
          GIF
        </Badge>
      ) : null}
    </div>
  );
}
