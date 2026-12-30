import { useEffect, useState } from "react";
import { useCanChange, useHostApi, useToast } from "@shipvoice/sdk-ui";
import {
  Alert,
  AlertDescription,
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
  AlertTitle,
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
  SelectLabel,
  SelectTrigger,
  SelectValue,
  Skeleton,
  Switch,
} from "@shipvoice/sdk-ui/kit";

/** What the Python half's '/settings' route answers. */
export interface Settings {
  /** The one pipeline kept in step; null keeps every pipeline. */
  pipeline: string | null;
  /** Each with its sub-pipelines and their stages, in Bigin's order. */
  pipelines: {
    id: string;
    name: string;
    subs: { name: string; stages: string[] }[];
  }[];
  /** Where a new contact's deal starts; null starts none. */
  deal: NewDeal | null;
  call_notes: boolean;
  /** Off reads Bigin and writes nothing to it. */
  writes: boolean;
  /** Why the last change was not made, when it was not. */
  refused: string | null;
}

/** A stage of a sub-pipeline, the pipeline by id and the rest by name. */
export interface NewDeal {
  pipeline: string;
  sub: string;
  stage: string;
}

/** What '/settings' takes: any of the four, null to clear one. */
export interface SettingsChange {
  pipeline?: string | null;
  deal?: NewDeal | null;
  call_notes?: boolean;
  writes?: boolean;
}

const EVERY = "every";

/** One value for the stage picker, and back. */
const place = (d: NewDeal): string =>
  JSON.stringify([d.pipeline, d.sub, d.stage]);
const placed = (value: string): NewDeal => {
  const [pipeline, sub, stage] = JSON.parse(value) as [string, string, string];
  return { pipeline, sub, stage };
};

/** The settings, above the account the console draws. */
export function SettingsPanel() {
  const api = useHostApi();
  const toast = useToast();
  const canChange = useCanChange();
  const [settings, setSettings] = useState<Settings | null>(null);
  const [error, setError] = useState<string | null>(null);
  // On before a stage is picked: the picker shows, nothing is saved yet.
  const [deals, setDeals] = useState(false);
  // Turning writing on sends what is waiting, so it is asked first.
  const [asking, setAsking] = useState(false);

  useEffect(() => {
    let live = true;
    api.get<Settings>("/settings").then(
      (s) => {
        if (!live) return;
        setSettings(s);
        setDeals(s.deal !== null);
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
      setDeals(saved.deal !== null || (next.deal === undefined && deals));
      if (saved.refused) toast.error(saved.refused);
      else toast.success(said);
    } catch (e) {
      toast.error(e instanceof Error ? e.message : "That was not changed.");
    }
  }

  function switchDeals(on: boolean): void {
    if (on) setDeals(true);
    else if (settings?.deal)
      void change({ deal: null }, "New contacts start no deal.");
    else setDeals(false);
  }

  // A deal starts on a board, so only in a pipeline kept in step.
  const kept = settings.pipelines.filter(
    (p) => settings.pipeline === null || p.id === settings.pipeline,
  );

  const pipelineName = (id: string): string =>
    settings.pipelines.find((p) => p.id === id)?.name ?? "That pipeline";

  return (
    <div className="flex flex-col gap-4">
      <div className="rounded-[22px] bg-background p-5 ring-1 ring-black/[.06]">
        <FieldGroup>
          <Field orientation="horizontal">
            <FieldContent>
              <FieldLabel htmlFor="bigin-writes">Write to Bigin</FieldLabel>
              <FieldDescription>
                {settings.writes
                  ? "Changes go both ways."
                  : "Off. ShipVoice reads Bigin and changes nothing there."}
              </FieldDescription>
            </FieldContent>
            <Switch
              id="bigin-writes"
              checked={settings.writes}
              disabled={!canChange}
              onCheckedChange={(on) =>
                on
                  ? setAsking(true)
                  : void change(
                      { writes: false },
                      "ShipVoice only reads Bigin now.",
                    )
              }
            />
          </Field>
          <FieldSeparator />
          <Field>
            <FieldLabel htmlFor="bigin-pipeline">Pipeline</FieldLabel>
            <Select
              disabled={!canChange}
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
              {settings.pipeline === null
                ? "Each pipeline becomes a board."
                : "It becomes a board."}{" "}
              {settings.writes
                ? "Deals move both ways."
                : "Deals come in from Bigin."}
            </FieldDescription>
          </Field>
          <FieldSeparator />
          <Field orientation="horizontal">
            <FieldContent>
              <FieldLabel htmlFor="bigin-deals">
                Start a deal for new contacts
              </FieldLabel>
              <FieldDescription>
                {settings.writes
                  ? "Each new contact in ShipVoice gets a deal in Bigin."
                  : "Each new contact gets a card here, and a deal in Bigin once writing is on."}
              </FieldDescription>
            </FieldContent>
            <Switch
              id="bigin-deals"
              checked={deals}
              disabled={!canChange}
              onCheckedChange={switchDeals}
            />
          </Field>
          {deals && (
            <Field>
              <Select
                disabled={!canChange}
                value={settings.deal ? place(settings.deal) : ""}
                onValueChange={(value) => {
                  // Radix clears a value that is not in the list with "".
                  if (!value) return;
                  const deal = placed(value);
                  void change({ deal }, `New contacts start in ${deal.stage}.`);
                }}
              >
                <SelectTrigger aria-label="Stage">
                  <SelectValue placeholder="Pick a stage" />
                </SelectTrigger>
                <SelectContent>
                  {kept.flatMap((p) =>
                    p.subs.map((sub) => (
                      <SelectGroup key={`${p.id}/${sub.name}`}>
                        <SelectLabel>
                          {p.subs.length > 1 && sub.name !== p.name
                            ? `${p.name}, ${sub.name}`
                            : p.name}
                        </SelectLabel>
                        {sub.stages.map((stage) => (
                          <SelectItem
                            key={stage}
                            value={place({
                              pipeline: p.id,
                              sub: sub.name,
                              stage,
                            })}
                          >
                            {stage}
                          </SelectItem>
                        ))}
                      </SelectGroup>
                    )),
                  )}
                </SelectContent>
              </Select>
            </Field>
          )}
          {settings.writes && (
            <>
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
                  disabled={!canChange}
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
            </>
          )}
        </FieldGroup>
      </div>
      <AlertDialog open={asking} onOpenChange={setAsking}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>Write to Bigin?</AlertDialogTitle>
            <AlertDialogDescription>
              Names, emails, tags and cards that changed here are sent to Bigin
              now, and every change after that.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Cancel</AlertDialogCancel>
            <AlertDialogAction
              onClick={() =>
                void change({ writes: true }, "ShipVoice writes to Bigin now.")
              }
            >
              Write to Bigin
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </div>
  );
}
