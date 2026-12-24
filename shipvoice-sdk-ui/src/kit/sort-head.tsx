/** A column heading that sorts its table: one press for the usual way round, another for the reverse. */
import { ArrowDown, ArrowUp, ChevronsUpDown } from "lucide-react";

import { cn } from "cn";
import { Button } from "./button.js";
import { TableHead } from "./table.js";

export type Sort<By extends string> = { by: By; down: boolean };

export function SortHead<By extends string>({
  by,
  label,
  sort,
  onSort,
  up = false,
  end = false,
  className,
}: {
  by: By;
  label: string;
  sort: Sort<By>;
  onSort: (sort: Sort<By>) => void;
  /** Starts from the lowest, such as names from A. Numbers and dates start from the top. */
  up?: boolean;
  /** Lines up with numbers, on the right. */
  end?: boolean;
  className?: string;
}) {
  const on = sort.by === by;
  const Icon = !on ? ChevronsUpDown : sort.down ? ArrowDown : ArrowUp;
  return (
    <TableHead
      aria-sort={on ? (sort.down ? "descending" : "ascending") : "none"}
      className={cn(end && "text-right", className)}
    >
      <Button
        variant="ghost"
        size="sm"
        onClick={() => onSort({ by, down: on ? !sort.down : !up })}
        className={cn(
          "h-auto min-h-7 px-2 text-[length:inherit] max-sm:whitespace-normal",
          end ? "-mr-2 flex-row-reverse text-right" : "-ml-2",
        )}
      >
        {label}
        <Icon className={cn("size-3.5", !on && "text-muted-foreground/60 max-xl:hidden")} />
      </Button>
    </TableHead>
  );
}
