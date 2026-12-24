import { cn } from "cn";
import { ToggleGroup } from "./toggle-group.js";

/**
 * One choice among a few, drawn as ReUI's segmented tabs: a soft track with
 * the picked one raised on it. It is still a toggle group underneath, so each
 * option is a radio to a screen reader and a click picks it. The options are
 * ToggleGroupItems, styled from here so every one of them matches.
 *
 * The spacing is above zero because the toggle group squares the corners of
 * touching items, and these sit apart on the track. Their radius is the track's
 * 10px less its 3px of padding, so the two curves run parallel.
 */
const TRACK = [
  "h-8 gap-0.5 rounded-lg bg-muted p-[3px]",
  // Never wider than its column: on a phone a long set scrolls inside itself.
  "max-w-full overflow-x-auto [scrollbar-width:none] [&>button]:shrink-0",
  "[&>button]:h-full [&>button]:min-w-0 [&>button]:rounded-[7px] [&>button]:border [&>button]:border-transparent",
  "[&>button]:px-2.5 [&>button]:text-[12.5px] [&>button]:font-medium [&>button]:text-foreground/60",
  "[&>button]:transition-all [&>button:hover]:bg-transparent [&>button:hover]:text-foreground",
  "[&>button[data-state=on]]:bg-background [&>button[data-state=on]]:text-foreground [&>button[data-state=on]]:shadow-sm",
  "[&>button:focus-visible]:border-foreground/40 [&>button:focus-visible]:ring-foreground/15",
  "[&>button:disabled]:opacity-45",
].join(" ");

export function Segments({ className, ...props }: React.ComponentProps<typeof ToggleGroup>) {
  return <ToggleGroup {...props} size="sm" spacing={0.5} className={cn(TRACK, className)} />;
}
