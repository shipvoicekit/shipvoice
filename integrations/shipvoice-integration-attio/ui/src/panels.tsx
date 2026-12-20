import { useEffect, useState } from "react";
import { useHostApi, useToast } from "@shipvoice/sdk-ui";
import {
  Alert,
  AlertDescription,
  AlertTitle,
  Card,
  CardContent,
  Field,
  FieldContent,
  FieldDescription,
  FieldGroup,
  FieldLabel,
  FieldSeparator,
  Select,
  SelectContent,
  SelectGroup,
  SelectItem,
  SelectTrigger,
  SelectValue,
  Skeleton,
  Switch,
} from "@shipvoice/sdk-ui/kit";

/** What the Python half's '/settings' route answers. */
export interface Settings {
  /** The one list kept in step with a board; null keeps none. */
  pipeline: string | null;
  lists: { id: string; name: string; stages: string[] }[];
  call_notes: boolean;
}

/** What '/settings' takes: either, null to unlink the list. */
export interface SettingsChange {
  pipeline?: string | null;
  call_notes?: boolean;
}

const NONE = "none";

/** Attio's one tab: which list is a board, and call notes. */
export function SyncPanel() {
  const api = useHostApi();
  const toast = useToast();
  const [settings, setSettings] = useState<Settings | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let live = true;
    api.get<Settings>("/settings").then(
      (s) => live && setSettings(s),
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
        <AlertTitle>Could not read Attio's settings</AlertTitle>
        <AlertDescription>{error}</AlertDescription>
      </Alert>
    );
  }
  if (!settings) {
    return <Skeleton aria-busy="true" className="h-48 w-full rounded-[22px]" />;
  }

  async function change(next: SettingsChange, said: string): Promise<void> {
    try {
      setSettings(await api.post<Settings>("/settings", next));
      toast.success(said);
    } catch (e) {
      toast.error(e instanceof Error ? e.message : "That was not changed.");
    }
  }

  const listName = (id: string): string =>
    settings.lists.find((l) => l.id === id)?.name ?? "That list";

  return (
    <Card>
      <CardContent>
        <FieldGroup>
          <Field className="max-w-sm">
            <FieldLabel htmlFor="attio-list">List</FieldLabel>
            <Select
              value={settings.pipeline ?? NONE}
              onValueChange={(id) =>
                void change(
                  { pipeline: id === NONE ? null : id },
                  id === NONE
                    ? "No Attio list is a board now."
                    : `${listName(id)} is a board now.`,
                )
              }
            >
              <SelectTrigger id="attio-list">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                <SelectGroup>
                  <SelectItem value={NONE}>No list</SelectItem>
                  {settings.lists.map((l) => (
                    <SelectItem key={l.id} value={l.id}>
                      {l.name}
                    </SelectItem>
                  ))}
                </SelectGroup>
              </SelectContent>
            </Select>
            <FieldDescription>
              Its stages become a board, kept in step both ways.
            </FieldDescription>
          </Field>
          <FieldSeparator />
          <Field orientation="horizontal">
            <FieldContent>
              <FieldLabel htmlFor="attio-notes">Call notes</FieldLabel>
              <FieldDescription>
                Each finished call is noted on the caller in Attio.
              </FieldDescription>
            </FieldContent>
            <Switch
              id="attio-notes"
              checked={settings.call_notes}
              onCheckedChange={(on) =>
                void change(
                  { call_notes: on },
                  on
                    ? "Call notes go to Attio."
                    : "Call notes no longer go to Attio.",
                )
              }
            />
          </Field>
        </FieldGroup>
      </CardContent>
    </Card>
  );
}
