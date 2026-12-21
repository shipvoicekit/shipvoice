import * as React from "react";
import { cn } from "cn";

import { CharCount } from "./char-count.js";

function Textarea({
  className,
  showCount = false,
  countMax,
  ...props
}: React.ComponentProps<"textarea"> & {
  /** A character count on the row under the field. */
  showCount?: boolean;
  /** What the count reads against, as 49/160. Not enforced. */
  countMax?: number;
}) {
  const field = (
    <textarea
      data-slot="textarea"
      className={cn(
        "flex field-sizing-content min-h-16 w-full rounded-lg border border-input bg-transparent px-2.5 py-2 text-base transition-colors outline-none placeholder:text-muted-foreground focus-visible:border-ring focus-visible:ring-3 focus-visible:ring-ring/50 disabled:cursor-not-allowed disabled:bg-input/50 disabled:opacity-50 aria-invalid:border-destructive aria-invalid:ring-3 aria-invalid:ring-destructive/20 md:text-sm dark:bg-input/30 dark:disabled:bg-input/80 dark:aria-invalid:border-destructive/50 dark:aria-invalid:ring-destructive/40",
        className,
      )}
      {...props}
    />
  );
  if (!showCount) return field;
  return (
    <div className="flex w-full flex-col gap-1">
      {field}
      <CharCount value={String(props.value ?? "")} max={countMax} />
    </div>
  );
}

export { Textarea };
