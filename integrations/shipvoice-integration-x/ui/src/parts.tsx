import { useTimeZone, useHostActions } from "@shipvoice/sdk-ui";
import type { ReactNode } from "react";
import { cn } from "@shipvoice/sdk-ui/kit";

import type { Post, PostStatus, XActions } from "./host.js";

/** The host's X account. A host without one has no use for this page. */
export function useX(): XActions {
  const { x } = useHostActions();
  if (!x) throw new Error("X's page needs its host's 'x' action.");
  return x;
}

const noSrc = (): null => null;

/** An address an img tag can load for a post's image, or null until there is one. */
export function useMediaSrc(url: string | null | undefined): string | null {
  // A host always has it or never does, so the same hook runs every time.
  const useSrc = useHostActions().media?.useSrc ?? noSrc;
  return useSrc(url);
}

const PILL = {
  secondary: "border-transparent bg-secondary text-secondary-foreground",
  warning:
    "border-warning/15 bg-warning/10 text-warning-foreground dark:border-warning/25 dark:bg-warning/15 dark:text-warning",
  info: "border-info/15 bg-info/10 text-info-foreground dark:border-info/25 dark:bg-info/15 dark:text-info",
  success:
    "border-success/15 bg-success/10 text-success-foreground dark:border-success/25 dark:bg-success/15 dark:text-success",
  destructive:
    "border-destructive/15 bg-destructive/10 text-destructive-foreground dark:border-destructive/25 dark:bg-destructive/15 dark:text-destructive",
};
export type PillTone = keyof typeof PILL;

/** What a post is, in a word and a tint. */
export function Pill({
  tone,
  children,
}: {
  tone: PillTone;
  children: ReactNode;
}) {
  return (
    <span
      className={cn(
        "relative inline-flex h-5 w-fit min-w-5 shrink-0 items-center justify-center gap-1 rounded-full border px-2 py-0.5 text-xs font-medium whitespace-nowrap",
        PILL[tone],
      )}
    >
      {children}
    </span>
  );
}

/** The four the filter offers; failed sits with rejected, as neither goes out. */
export type StatusGroup = "review" | "scheduled" | "posted" | "rejected";

export const GROUPS: { id: StatusGroup; label: string }[] = [
  { id: "review", label: "Needs review" },
  { id: "scheduled", label: "Scheduled" },
  { id: "posted", label: "Posted" },
  { id: "rejected", label: "Rejected" },
];

export function groupOf(status: PostStatus): StatusGroup {
  if (status === "pending" || status === "draft") return "review";
  if (status === "failed" || status === "rejected") return "rejected";
  return status;
}

const LABEL: Record<PostStatus, string> = {
  draft: "Needs review",
  pending: "Needs review",
  scheduled: "Scheduled",
  posted: "Posted",
  rejected: "Rejected",
  failed: "Failed",
};

const TONE = {
  review: "warning",
  scheduled: "info",
  posted: "success",
  rejected: "destructive",
} as const satisfies Record<StatusGroup, PillTone>;

export function StatusPill({ status }: { status: PostStatus }) {
  return <Pill tone={TONE[groupOf(status)]}>{LABEL[status]}</Pill>;
}

/** Waits for a person in Review. */
export function waiting(p: Post): boolean {
  return groupOf(p.status) === "review";
}

/** When it goes out, or went out; null for a draft with no slot yet. */
export function timeOf(p: Post): string | null {
  return p.posted_at ?? p.scheduled_for;
}

/** Times as the host shows them. */
export function useTimes() {
  const timeZone = useTimeZone();
  const zoned = (
    o: Intl.DateTimeFormatOptions,
  ): Intl.DateTimeFormatOptions => ({ timeZone, ...o });
  return {
    zoned,
    /** "Dec 11, 9:14 AM". */
    shortWhen: (at: string | null): string =>
      at
        ? new Date(at).toLocaleString(
            [],
            zoned({
              month: "short",
              day: "numeric",
              hour: "numeric",
              minute: "2-digit",
            }),
          )
        : "No time yet",
    /** "9:14 AM". */
    clock: (at: string): string =>
      new Date(at).toLocaleTimeString(
        [],
        zoned({ hour: "numeric", minute: "2-digit" }),
      ),
  };
}

export function initials(name: string): string {
  const words = name
    .replace(/^@/, "")
    .split(/[\s_]+/)
    .filter(Boolean);
  const two =
    words.length > 1
      ? words[0]!.charAt(0) + words[1]!.charAt(0)
      : (words[0] ?? "?").slice(0, 2);
  return two.toUpperCase();
}
