/**
 * A coloured label: shadcn's Badge in the console's status tones, at three
 * sizes.
 *
 *   bold     a status or a delta
 *   subtle   a price
 *   caption  a small tag, like Reads or Writes
 */
import type { HTMLAttributes, Ref } from "react";

import { cn } from "cn";
import { Badge } from "./badge.js";

type ChipVariant = "bold" | "subtle" | "caption";
export type ChipColor = "success" | "warning" | "brand" | "neutral" | "soft";

const TONE: Record<ChipColor, "success" | "warning" | "brand" | "secondary" | "outline"> = {
  success: "success",
  warning: "warning",
  brand: "brand",
  neutral: "secondary",
  soft: "outline",
};

const SIZE: Record<ChipVariant, string> = {
  bold: "h-6 text-[13px]",
  subtle: "h-7 text-[13px]",
  caption: "h-5 text-[11.5px]",
};

export function Chip({
  variant = "bold",
  color = "neutral",
  className,
  ref,
  ...props
}: HTMLAttributes<HTMLSpanElement> & {
  variant?: ChipVariant;
  color?: ChipColor;
  ref?: Ref<HTMLSpanElement>;
}) {
  return (
    <Badge
      ref={ref}
      variant={TONE[color]}
      className={cn(SIZE[variant], color === "neutral" && "text-muted-foreground", className)}
      {...props}
    />
  );
}
