/**
 * The pager under a list a server pages: "51 to 100 of 1,712" with Previous
 * and Next, the same shape as the Campaigns leads tab. Drawn only when there
 * is more than one page.
 */
import { Button } from "./button.js";

const count = (n: number): string => n.toLocaleString();

export function Pager({
  offset,
  shown,
  total,
  onOffset,
  pageSize,
  label = "Pages",
}: {
  /** How many come before this page. */
  offset: number;
  /** How many are on this page. */
  shown: number;
  total: number;
  pageSize: number;
  onOffset: (offset: number) => void;
  label?: string;
}) {
  if (total <= pageSize) return null;
  return (
    <nav
      aria-label={label}
      className="flex items-center justify-between gap-3 text-[12px] text-muted-foreground tabular-nums"
    >
      <span>
        {count(offset + 1)} to {count(offset + shown)} of {count(total)}
      </span>
      <span className="flex gap-2">
        <Button
          variant="outline"
          size="sm"
          disabled={offset === 0}
          onClick={() => onOffset(Math.max(0, offset - pageSize))}
        >
          Previous
        </Button>
        <Button
          variant="outline"
          size="sm"
          disabled={offset + shown >= total}
          onClick={() => onOffset(offset + pageSize)}
        >
          Next
        </Button>
      </span>
    </nav>
  );
}
