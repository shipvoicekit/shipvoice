import type { ReactNode } from "react";
import { cn } from "@shipvoice/sdk-ui/kit";

export interface PanelProps {
  title?: ReactNode;
  caption?: ReactNode;
  aside?: ReactNode;
  className?: string;
  children: ReactNode;
}

/** The card every block is drawn in. */
export function Panel({ title, caption, aside, className, children }: PanelProps) {
  return (
    <section
      className={cn(
        "flex flex-col gap-4 rounded-[22px] bg-background p-5 ring-1 ring-black/[.06]",
        className,
      )}
    >
      {title && (
        <div className="flex items-start justify-between gap-4">
          <div className="flex flex-col gap-1">
            <h3 className="text-[15px] font-semibold">{title}</h3>
            {caption && <p className="text-[13px] text-muted-foreground">{caption}</p>}
          </div>
          {aside && (
            <div className="flex-none text-[13px] text-muted-foreground tabular-nums">{aside}</div>
          )}
        </div>
      )}
      {children}
    </section>
  );
}
