/** A coloured label: the kit's Badge in the console's status tones, at three sizes. */
import { Badge, cn } from "@shipvoice/sdk-ui/kit";
import type { HTMLAttributes } from "react";

type ChipVariant = "bold" | "subtle" | "caption";
export type ChipColor = "success" | "warning" | "brand" | "neutral" | "soft";

const TONE: Record<
  ChipColor,
  "success" | "warning" | "brand" | "secondary" | "outline"
> = {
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
  ...props
}: HTMLAttributes<HTMLSpanElement> & {
  variant?: ChipVariant;
  color?: ChipColor;
}) {
  return (
    <Badge
      variant={TONE[color]}
      className={cn(
        SIZE[variant],
        color === "neutral" && "text-muted-foreground",
        className,
      )}
      {...props}
    />
  );
}
