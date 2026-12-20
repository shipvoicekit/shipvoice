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
  /** What needs attention, in plain words; null when all is well. */
  problem: { title: string; detail: string } | null;
  /** The campaign new contacts join, by name; null calls no new leads. */
  campaign: string | null;
  campaigns: string[];
  /** The one pipeline kept in step; null keeps every pipeline. */
  pipeline: string | null;
  pipelines: { id: string; name: string }[];
  call_notes: boolean;
  /** Why the last change was not made, when it was not. */
  refused: string | null;
}

/** What '/settings' takes: any of the three, null to clear one. */
export interface SettingsChange {
  campaign?: string | null;
  pipeline?: string | null;
  call_notes?: boolean;
}

const EVERY = "every";

/** Bigin's one tab: a line only when something needs attention, and three settings. */
export function SyncPanel() {
  const api = useHostApi();
  const toast = useToast();
  const [settings, setSettings] = useState<Settings | null>(null);
  const [error, setError] = useState<string | null>(null);
  // On before a campaign is picked: the picker shows, nothing is saved yet.
  const [leads, setLeads] = useState(false);

  useEffect(() => {
    let live = true;
    api.get<Settings>("/settings").then(
      (s) => {
        if (!live) return;
        setSettings(s);
        setLeads(s.campaign !== null);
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
        <AlertTitle>Could not read Bigin's settings</AlertTitle>
        <AlertDescription>{error}</AlertDescription>
      </Alert>
    );
  }
  if (!settings) {
    return <Skeleton aria-busy="true" className="h-64 w-full rounded-[22px]" />;
  }

  async function change(next: SettingsChange, said: string): Promise<void> {
    try {
      const saved = await api.post<Settings>("/settings", next);
      setSettings(saved);
      setLeads(
        saved.campaign !== null || (next.campaign === undefined && leads),
      );
      if (saved.refused) toast.error(saved.refused);
      else toast.success(said);
    } catch (e) {
      toast.error(e instanceof Error ? e.message : "That was not changed.");
    }
  }

  function switchLeads(on: boolean): void {
    if (on) setLeads(true);
    else if (settings?.campaign)
      void change({ campaign: null }, "New Bigin leads are not called.");
    else setLeads(false);
  }

  const pipelineName = (id: string): string =>
    settings.pipelines.find((p) => p.id === id)?.name ?? "That pipeline";

  return (
    <div className="flex flex-col gap-4">
      {settings.problem && (
        <Alert>
          <AlertTitle>{settings.problem.title}</AlertTitle>
          <AlertDescription>{settings.problem.detail}</AlertDescription>
        </Alert>
      )}
      <Card>
        <CardContent>
          <FieldGroup>
            <Field orientation="horizontal">
              <FieldContent>
                <FieldLabel htmlFor="bigin-leads">Call new leads</FieldLabel>
                <FieldDescription>
                  Each new contact with a number joins a campaign.
                </FieldDescription>
              </FieldContent>
              <Switch
                id="bigin-leads"
                checked={leads}
                onCheckedChange={switchLeads}
              />
            </Field>
            {leads && (
              <Field className="max-w-sm">
                <FieldLabel htmlFor="bigin-campaign">Campaign</FieldLabel>
                <Select
                  value={settings.campaign ?? ""}
                  onValueChange={(name) =>
                    void change({ campaign: name }, `New leads join ${name}.`)
                  }
                >
                  <SelectTrigger id="bigin-campaign">
                    <SelectValue placeholder="Pick a campaign" />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectGroup>
                      {settings.campaigns.map((name) => (
                        <SelectItem key={name} value={name}>
                          {name}
                        </SelectItem>
                      ))}
                    </SelectGroup>
                  </SelectContent>
                </Select>
              </Field>
            )}
            <FieldSeparator />
            <Field className="max-w-sm">
              <FieldLabel htmlFor="bigin-pipeline">Pipeline</FieldLabel>
              <Select
                value={settings.pipeline ?? EVERY}
                onValueChange={(id) =>
                  void change(
                    { pipeline: id === EVERY ? null : id },
                    id === EVERY
                      ? "Every pipeline is a board now."
                      : `${pipelineName(id)} is a board now.`,
                  )
                }
              >
                <SelectTrigger id="bigin-pipeline">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  <SelectGroup>
                    <SelectItem value={EVERY}>Every pipeline</SelectItem>
                    {settings.pipelines.map((p) => (
                      <SelectItem key={p.id} value={p.id}>
                        {p.name}
                      </SelectItem>
                    ))}
                  </SelectGroup>
                </SelectContent>
              </Select>
              <FieldDescription>
                Its deals and stages become a board, kept in step both ways.
              </FieldDescription>
            </Field>
            <FieldSeparator />
            <Field orientation="horizontal">
              <FieldContent>
                <FieldLabel htmlFor="bigin-notes">Call notes</FieldLabel>
                <FieldDescription>
                  Each finished call is noted on the caller in Bigin.
                </FieldDescription>
              </FieldContent>
              <Switch
                id="bigin-notes"
                checked={settings.call_notes}
                onCheckedChange={(on) =>
                  void change(
                    { call_notes: on },
                    on
                      ? "Call notes go to Bigin."
                      : "Call notes no longer go to Bigin.",
                  )
                }
              />
            </Field>
          </FieldGroup>
        </CardContent>
      </Card>
    </div>
  );
}
