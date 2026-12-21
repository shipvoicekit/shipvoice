import { cn } from "cn";

/**
 * How long a piece of text is, on the hint row under its field: "49/160"
 * against a limit, else "49 characters". A
 * prompt also says its rough size in tokens, about four characters each,
 * since that is what a model reads and is billed by.
 */
export function CharCount({
  value,
  max,
  tokens = false,
  className,
}: {
  value: string;
  max?: number;
  tokens?: boolean;
  className?: string;
}): React.JSX.Element {
  const n = value.length;
  const over = max !== undefined && n > max;
  const fmt = (x: number): string => x.toLocaleString("en-US");
  return (
    <span
      className={cn(
        "ms-auto shrink-0 text-[12px] text-muted-foreground tabular-nums",
        over && "text-destructive",
        className,
      )}
    >
      {max !== undefined
        ? `${fmt(n)}/${fmt(max)}`
        : `${fmt(n)} ${n === 1 ? "character" : "characters"}`}
      {tokens && n > 0 && `, about ${fmt(Math.ceil(n / 4))} tokens`}
    </span>
  );
}
