import { useCanChange, useHostApi, useToast } from "@shipvoice/sdk-ui";
import {
  Alert,
  AlertDescription,
  AlertTitle,
  Button,
  Field,
  FieldDescription,
  FieldGroup,
  FieldLabel,
  FieldSeparator,
  Input,
  Select,
  SelectContent,
  SelectGroup,
  SelectItem,
  SelectTrigger,
  SelectValue,
  Skeleton,
} from "@shipvoice/sdk-ui/kit";
import { useEffect, useState } from "react";

/** A staff member's service, by Setmore's own ids. */
export interface Consult {
  staff: string;
  service: string;
}

/** What the Python half's '/settings' route answers. */
export interface Settings {
  /** What agents book on a call; null until one is picked. */
  consult: Consult | null;
  /** Each staff member with the free consults they do. */
  people: {
    id: string;
    name: string;
    consults: { id: string; title: string }[];
  }[];
  paid_page: string;
  /** What needs attention, in plain words. */
  problem: string | null;
  /** Why the last change was not made, when it was not. */
  refused: string | null;
}

/** What '/settings' takes: either or both. */
export interface SettingsChange {
  consult?: Consult;
  paid_page?: string;
}

/** One value for the picker, and back. */
const place = (c: Consult): string => JSON.stringify([c.staff, c.service]);
const placed = (value: string): Consult => {
  const [staff, service] = JSON.parse(value) as [string, string];
  return { staff, service };
};

/** The settings, beside the account the console draws. */
export function SettingsPanel() {
  const api = useHostApi();
  const toast = useToast();
  const canChange = useCanChange();
  const [settings, setSettings] = useState<Settings | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [page, setPage] = useState("");
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    let live = true;
    api.get<Settings>("/settings").then(
      (s) => {
        if (!live) return;
        setSettings(s);
        setPage(s.paid_page);
      },
      (e: unknown) =>
        live && setError(e instanceof Error ? e.message : String(e)),
    );
    return () => {
      live = false;
    };
  }, [api]);

  if (error) {
    return (
      <Alert variant="destructive">
        <AlertTitle>Could not read Setmore&apos;s settings</AlertTitle>
        <AlertDescription>{error}</AlertDescription>
      </Alert>
    );
  }
  if (!settings) {
    return <Skeleton aria-busy="true" className="h-64 w-full rounded-[22px]" />;
  }

  async function change(next: SettingsChange, said: string): Promise<void> {
    setSaving(true);
    try {
      const saved = await api.post<Settings>("/settings", next);
      setSettings(saved);
      if (saved.refused) toast.error(saved.refused);
      else toast.success(said);
    } catch (e) {
      toast.error(e instanceof Error ? e.message : "That was not changed.");
    } finally {
      setSaving(false);
    }
  }

  const changed = page.trim() !== settings.paid_page;

  return (
    <div className="flex flex-col gap-4">
      {settings.problem && (
        <Alert variant="destructive">
          <AlertDescription>{settings.problem}</AlertDescription>
        </Alert>
      )}
      <div className="rounded-[22px] bg-background p-5 ring-1 ring-black/[.06]">
        <FieldGroup>
          <Field>
            <FieldLabel htmlFor="setmore-consult">
              Consult agents book
            </FieldLabel>
            <Select
              disabled={!canChange || saving || settings.people.length === 0}
              value={settings.consult ? place(settings.consult) : ""}
              onValueChange={(value) => {
                // Radix clears a value that is not in the list with "".
                if (!value) return;
                void change(
                  { consult: placed(value) },
                  "Agents book this consult now.",
                );
              }}
            >
              <SelectTrigger id="setmore-consult">
                <SelectValue placeholder="Pick a consult" />
              </SelectTrigger>
              <SelectContent>
                <SelectGroup>
                  {settings.people.flatMap((person) =>
                    person.consults.map((c) => (
                      <SelectItem
                        key={`${person.id}/${c.id}`}
                        value={place({ staff: person.id, service: c.id })}
                      >
                        {`${c.title} with ${person.name}`}
                      </SelectItem>
                    )),
                  )}
                </SelectGroup>
              </SelectContent>
            </Select>
            <FieldDescription>
              Free consults only. A paid one is booked on its own page.
            </FieldDescription>
          </Field>
          <FieldSeparator />
          <form
            onSubmit={(e) => {
              e.preventDefault();
              if (changed)
                void change({ paid_page: page.trim() }, "The page was saved.");
            }}
          >
            <Field>
              <FieldLabel htmlFor="setmore-paid-page">
                Paid consult page
              </FieldLabel>
              <div className="flex gap-2">
                <Input
                  id="setmore-paid-page"
                  type="url"
                  className="min-w-0 flex-1"
                  placeholder="https://yourname.setmore.com"
                  value={page}
                  disabled={!canChange}
                  onChange={(e) => setPage(e.target.value)}
                />
                {changed && (
                  <Button type="submit" disabled={saving}>
                    Save
                  </Button>
                )}
              </div>
              <FieldDescription>
                Agents email this link to a caller who wants a paid consult.
              </FieldDescription>
            </Field>
          </form>
        </FieldGroup>
      </div>
    </div>
  );
}
