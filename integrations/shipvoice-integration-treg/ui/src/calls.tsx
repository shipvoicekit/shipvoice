import { ago } from "@shipvoice/sdk-ui";
import {
  Chip,
  Alert,
  AlertDescription,
  Empty,
  EmptyDescription,
  EmptyHeader,
  EmptyTitle,
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
  ToggleGroup,
  ToggleGroupItem,
  Skeleton,
} from "@shipvoice/sdk-ui/kit";
import { useEffect, useState } from "react";

import type { TregCall, TregUse } from "./host.js";
import { ALL, USES, USE_LABEL, usd, useTreg } from "./parts.js";

export function Calls() {
  const treg = useTreg();
  const [use, setUse] = useState<string>(ALL);
  const [calls, setCalls] = useState<{ use: string; list: TregCall[] } | null>(
    null,
  );
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    let live = true;
    treg
      .calls(use === ALL ? null : (use as TregUse))
      .then((list) => live && setCalls({ use, list }))
      .catch(() => live && setFailed(true));
    return () => {
      live = false;
    };
  }, [use]);

  const list = calls?.use === use ? calls.list : null;
  return (
    <>
      <ToggleGroup
        type="single"
        variant="outline"
        size="sm"
        value={use}
        onValueChange={(v) => v && setUse(v)}
        aria-label="Show calls from"
        className="self-start"
      >
        <ToggleGroupItem value={ALL}>All</ToggleGroupItem>
        {USES.map((u) => (
          <ToggleGroupItem key={u.id} value={u.id}>
            {u.label}
          </ToggleGroupItem>
        ))}
      </ToggleGroup>
      {failed ? (
        <Alert variant="destructive">
          <AlertDescription>The calls could not be read.</AlertDescription>
        </Alert>
      ) : list === null ? (
        <div
          aria-busy="true"
          aria-label="Loading calls"
          className="flex flex-col gap-2"
        >
          <Skeleton className="h-10 w-full rounded-[10px]" />
          <Skeleton className="h-10 w-full rounded-[10px]" />
        </div>
      ) : list.length === 0 ? (
        <Empty className="border border-dashed">
          <EmptyHeader>
            <EmptyTitle>No calls yet</EmptyTitle>
            <EmptyDescription>
              Each call to Treg shows here with what it cost.
            </EmptyDescription>
          </EmptyHeader>
        </Empty>
      ) : (
        <div className="overflow-x-auto rounded-[18px] ring-1 ring-black/[.06]">
          <Table aria-label="Treg calls">
            <TableHeader>
              <TableRow className="hover:bg-transparent">
                <TableHead className="pl-5">When</TableHead>
                <TableHead>Use</TableHead>
                <TableHead>Tool</TableHead>
                <TableHead>Answered by</TableHead>
                <TableHead>Asked by</TableHead>
                <TableHead className="pr-5 text-right">Cost</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {list.map((c) => (
                <TableRow key={c.id} className="h-14">
                  <TableCell className="pl-5 whitespace-nowrap text-muted-foreground">
                    {ago(c.at)}
                  </TableCell>
                  <TableCell className="whitespace-nowrap">
                    {USE_LABEL[c.use]}
                  </TableCell>
                  <TableCell className="font-mono text-[12.5px]">
                    {c.tool}
                  </TableCell>
                  <TableCell className="whitespace-nowrap">
                    {c.found ? (
                      c.served_by
                    ) : (
                      <Chip variant="caption" color="soft">
                        Nothing found
                      </Chip>
                    )}
                  </TableCell>
                  <TableCell className="whitespace-nowrap">
                    {c.asked_by}
                  </TableCell>
                  <TableCell className="pr-5 text-right tabular-nums">
                    {usd(c.cost_usd)}
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </div>
      )}
    </>
  );
}
