import { useToast } from "@shipvoice/sdk-ui";
import {
  Alert,
  AlertDescription,
  Button,
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
  Empty,
  EmptyDescription,
  EmptyHeader,
  EmptyTitle,
  Field,
  FieldContent,
  FieldDescription,
  FieldLabel,
  InputGroup,
  InputGroupAddon,
  InputGroupInput,
  Select,
  SelectContent,
  SelectGroup,
  SelectItem,
  SelectTrigger,
  SelectValue,
  Separator,
  Spinner,
  Switch,
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
  Skeleton,
} from "@shipvoice/sdk-ui/kit";
import { Search } from "lucide-react";
import { Fragment, useEffect, useState } from "react";

import type { TregCatalogPage, TregState, TregTool } from "./host.js";
import { ALL, price, useTreg } from "./parts.js";

export function Tools({
  state,
  onSaved,
}: {
  state: TregState;
  onSaved: (s: TregState) => void;
}) {
  const treg = useTreg();
  const toast = useToast();
  // What is typed, and what was last asked: the list follows the asked words.
  const [q, setQ] = useState("");
  const [asked, setAsked] = useState("");
  const [category, setCategory] = useState<string>(ALL);
  const [page, setPage] = useState<{
    key: string;
    tools: TregTool[];
    total: number;
    categories: TregCatalogPage["categories"];
  } | null>(null);
  const [more, setMore] = useState(false);
  // The list that could not be read, by its key.
  const [failedKey, setFailedKey] = useState<string | null>(null);
  // The tool open in its dialog.
  const [open, setOpen] = useState<TregTool | null>(null);
  const key = `${asked}:${category}`;

  useEffect(() => {
    let live = true;
    treg
      .catalog({
        q: asked,
        category: category === ALL ? null : category,
        offset: 0,
      })
      .then((found) => live && setPage({ key, ...found }))
      .catch(() => live && setFailedKey(key));
    return () => {
      live = false;
    };
  }, [asked, category, key]);

  const shown = page?.key === key ? page : null;
  const failed = failedKey === key;

  async function showMore(): Promise<void> {
    if (!shown) return;
    setMore(true);
    try {
      const next = await treg.catalog({
        q: asked,
        category: category === ALL ? null : category,
        offset: shown.tools.length,
      });
      setPage({ ...shown, tools: [...shown.tools, ...next.tools] });
    } catch {
      toast.error("More tools could not be read.");
    } finally {
      setMore(false);
    }
  }

  // The tool being switched, so only its switch waits.
  const [switching, setSwitching] = useState<string | null>(null);
  const isOn = (id: string): boolean => state.enabled_tools.includes(id);
  async function toggle(t: TregTool, on: boolean): Promise<void> {
    setSwitching(t.id);
    try {
      onSaved(await treg.setTool(t.id, on));
    } catch {
      toast.error(`${t.name} could not be turned ${on ? "on" : "off"}.`);
    } finally {
      setSwitching(null);
    }
  }

  // Rows by category, in the order the categories first appear.
  const groups: { name: string; tools: TregTool[] }[] = [];
  for (const t of shown?.tools ?? []) {
    const group = groups.find((g) => g.name === t.category);
    if (group) group.tools.push(t);
    else groups.push({ name: t.category, tools: [t] });
  }
  const all = shown?.categories.reduce((n, c) => n + c.count, 0) ?? 0;

  return (
    <>
      <form
        className="flex flex-wrap gap-2"
        onSubmit={(e) => {
          e.preventDefault();
          setAsked(q.trim());
          setCategory(ALL);
        }}
      >
        <InputGroup className="min-w-56 flex-1">
          <InputGroupInput
            aria-label="Search Treg's catalog"
            placeholder="work email, company headcount, LinkedIn posts, Google results"
            value={q}
            onChange={(e) => {
              setQ(e.target.value);
              if (!e.target.value.trim() && asked) setAsked("");
            }}
          />
          <InputGroupAddon>
            <Search />
          </InputGroupAddon>
        </InputGroup>
        <Select value={category} onValueChange={setCategory}>
          <SelectTrigger aria-label="Category" className="w-56">
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            <SelectGroup>
              <SelectItem value={ALL}>
                Every category{shown ? ` (${all.toLocaleString()})` : ""}
              </SelectItem>
              {(shown?.categories ?? []).map((c) => (
                <SelectItem key={c.name} value={c.name}>
                  {c.name} ({c.count.toLocaleString()})
                </SelectItem>
              ))}
            </SelectGroup>
          </SelectContent>
        </Select>
        <Button type="submit" variant="outline" disabled={q.trim() === asked}>
          Search
        </Button>
      </form>

      {failed ? (
        <Alert variant="destructive">
          <AlertDescription>
            Treg&apos;s catalog could not be read.
          </AlertDescription>
        </Alert>
      ) : shown === null ? (
        <div
          aria-busy="true"
          aria-label="Loading tools"
          className="flex flex-col gap-2"
        >
          <Skeleton className="h-14 w-full rounded-[10px]" />
          <Skeleton className="h-14 w-full rounded-[10px]" />
          <Skeleton className="h-14 w-full rounded-[10px]" />
        </div>
      ) : shown.tools.length === 0 ? (
        <Empty className="border border-dashed">
          <EmptyHeader>
            <EmptyTitle>No tool matches</EmptyTitle>
            <EmptyDescription>
              Try what you want back, such as a work email.
            </EmptyDescription>
          </EmptyHeader>
        </Empty>
      ) : (
        <>
          <div className="overflow-x-auto rounded-[18px] ring-1 ring-black/[.06]">
            <Table aria-label="Treg tools" className="table-fixed">
              <TableHeader>
                <TableRow className="hover:bg-transparent">
                  <TableHead className="pl-5">Tool</TableHead>
                  <TableHead className="w-44">From</TableHead>
                  <TableHead className="w-36 text-right">Price</TableHead>
                  <TableHead className="w-20 pr-5 text-right">On</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {groups.map((g) => (
                  <Fragment key={g.name}>
                    <TableRow className="bg-muted/40 hover:bg-muted/40">
                      <TableCell
                        colSpan={4}
                        className="py-2 pl-5 text-[13px] font-medium text-muted-foreground"
                      >
                        {g.name}
                      </TableCell>
                    </TableRow>
                    {g.tools.map((t) => (
                      <TableRow
                        key={t.id}
                        className="cursor-pointer"
                        onClick={() => setOpen(t)}
                      >
                        <TableCell className="py-3 pl-5 whitespace-normal">
                          <div className="flex min-w-0 flex-col gap-0.5">
                            <span className="flex flex-wrap items-center gap-2">
                              <button
                                type="button"
                                className="text-left font-medium underline-offset-4 hover:underline"
                                onClick={(e) => {
                                  e.stopPropagation();
                                  setOpen(t);
                                }}
                              >
                                {t.name}
                              </button>
                            </span>
                            <span className="font-mono text-[12.5px] break-all text-muted-foreground">
                              {t.id}
                            </span>
                            <span className="max-w-[52ch] text-[13px] whitespace-normal text-muted-foreground">
                              {t.summary}
                            </span>
                          </div>
                        </TableCell>
                        <TableCell className="whitespace-normal break-words">
                          {t.provider}
                        </TableCell>
                        <TableCell className="text-right whitespace-normal tabular-nums">
                          {price(t)}
                        </TableCell>
                        <TableCell
                          className="pr-5 text-right"
                          onClick={(e) => e.stopPropagation()}
                        >
                          <Switch
                            aria-label={`Turn ${t.name} on`}
                            checked={isOn(t.id)}
                            disabled={switching === t.id || !state.connected}
                            onCheckedChange={(on) => void toggle(t, on)}
                          />
                        </TableCell>
                      </TableRow>
                    ))}
                  </Fragment>
                ))}
              </TableBody>
            </Table>
          </div>
          <div className="flex items-center gap-3">
            <span className="text-[13px] text-muted-foreground">
              {shown.tools.length.toLocaleString()} of{" "}
              {shown.total.toLocaleString()} tools
            </span>
            {shown.tools.length < shown.total && (
              <Button
                variant="outline"
                size="sm"
                disabled={more}
                onClick={() => void showMore()}
              >
                {more && <Spinner data-icon="inline-start" />}
                Show more
              </Button>
            )}
          </div>
        </>
      )}

      <Dialog open={open !== null} onOpenChange={(o) => !o && setOpen(null)}>
        <DialogContent className="sm:max-w-lg">
          {open && (
            <>
              <DialogHeader>
                <DialogTitle>{open.name}</DialogTitle>
                <DialogDescription>{open.summary}</DialogDescription>
              </DialogHeader>
              <dl className="grid grid-cols-[auto_1fr] gap-x-6 gap-y-2 text-[14px]">
                <dt className="text-muted-foreground">Tool</dt>
                <dd className="font-mono text-[13px] break-all">{open.id}</dd>
                <dt className="text-muted-foreground">From</dt>
                <dd>{open.provider}</dd>
                <dt className="text-muted-foreground">Price</dt>
                <dd className="tabular-nums">{price(open)}</dd>
                <dt className="text-muted-foreground">Category</dt>
                <dd>{open.category}</dd>
              </dl>
              <Separator />
              <Field orientation="horizontal">
                <FieldContent>
                  <FieldLabel htmlFor="treg-tool-on">Turned on</FieldLabel>
                  <FieldDescription>
                    AI and agents may call it, under the limits on Settings.
                    Off, nothing calls it.
                  </FieldDescription>
                </FieldContent>
                <Switch
                  id="treg-tool-on"
                  checked={isOn(open.id)}
                  disabled={switching === open.id || !state.connected}
                  onCheckedChange={(on) => void toggle(open, on)}
                />
              </Field>
            </>
          )}
        </DialogContent>
      </Dialog>
    </>
  );
}
