import {
  Alert,
  AlertDescription,
  Button,
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  Field,
  FieldDescription,
  FieldGroup,
  FieldLabel,
  Input,
  Select,
  SelectContent,
  SelectGroup,
  SelectItem,
  SelectTrigger,
  SelectValue,
  Spinner,
} from "@shipvoice/sdk-ui/kit";
import { useToast } from "@shipvoice/sdk-ui";
import {
  usePro,
  type ProjectSecret,
  type InstantlyLinks,
  type InstantlyState,
} from "./pro.js";
import { useEffect, useState } from "react";
/**
 * A link of each person's own, made as they are added to a campaign (the
 * founder, 2026-12-17): the variable the sequence names, such as
 * report_link, the client's link maker, and the project secret it is called
 * with. The secret's value never shows here, only its name.
 */

const EMPTY: InstantlyLinks = { variable: "", url: "", secret: "", by: "" };

export function CampaignLinks({
  projectId,
  links,
  open,
  onOpenChange,
  onSaved,
}: {
  projectId: string;
  links: InstantlyLinks | null;
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onSaved: (state: InstantlyState) => void;
}): React.JSX.Element {
  const toast = useToast();
  const { listSecrets, setInstantlyLinks } = usePro();
  const [form, setForm] = useState<InstantlyLinks>(links ?? EMPTY);
  const [secrets, setSecrets] = useState<ProjectSecret[] | null>(null);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);

  useEffect(() => {
    if (!open) return;
    let live = true;
    listSecrets(projectId)
      .then((s) => live && setSecrets(s))
      .catch(() => live && setSecrets([]));
    return () => {
      live = false;
    };
  }, [open, projectId]);

  const ready =
    /^[A-Za-z_]\w*$/.test(form.variable) &&
    form.url.startsWith("https://") &&
    !!form.secret;

  async function save(next: InstantlyLinks | null): Promise<void> {
    setBusy(true);
    setProblem(null);
    try {
      onSaved(await setInstantlyLinks(projectId, next));
      toast.success(
        next
          ? `Each person's ${next.variable} is made as they are added.`
          : "Links are off.",
      );
      onOpenChange(false);
    } catch (e) {
      setProblem(
        e instanceof Error ? e.message : "The links could not be saved.",
      );
    } finally {
      setBusy(false);
    }
  }

  return (
    <Dialog open={open} onOpenChange={(o) => !busy && onOpenChange(o)}>
      <DialogContent className="sm:max-w-lg">
        <DialogHeader>
          <DialogTitle>Links made per person</DialogTitle>
          <DialogDescription>
            When people are added to a campaign, each gets a link made for their
            company website, from their contact or their work email.
          </DialogDescription>
        </DialogHeader>
        <FieldGroup>
          <Field>
            <FieldLabel htmlFor="links-variable">Variable</FieldLabel>
            <Input
              id="links-variable"
              placeholder="report_link"
              value={form.variable}
              onChange={(e) =>
                setForm({ ...form, variable: e.target.value.trim() })
              }
            />
          </Field>
          <Field>
            <FieldLabel htmlFor="links-url">Link maker</FieldLabel>
            <Input
              id="links-url"
              value={form.url}
              onChange={(e) => setForm({ ...form, url: e.target.value.trim() })}
              placeholder="https://"
            />
            <FieldDescription>
              Takes a list of websites and answers one link each.
            </FieldDescription>
          </Field>
          <Field>
            <FieldLabel htmlFor="links-secret">Token</FieldLabel>
            <Select
              value={form.secret}
              onValueChange={(v) => setForm({ ...form, secret: v })}
            >
              <SelectTrigger id="links-secret">
                <SelectValue
                  placeholder={
                    secrets?.length ? "Pick a secret" : "No secrets yet"
                  }
                />
              </SelectTrigger>
              <SelectContent>
                <SelectGroup>
                  {(secrets ?? []).map((s) => (
                    <SelectItem key={s.name} value={s.name}>
                      {s.name}
                    </SelectItem>
                  ))}
                </SelectGroup>
              </SelectContent>
            </Select>
            <FieldDescription>
              A secret saved on this client, sent as the bearer token.
            </FieldDescription>
          </Field>
          <Field>
            <FieldLabel htmlFor="links-by">Made by</FieldLabel>
            <Input
              id="links-by"
              value={form.by}
              onChange={(e) =>
                setForm({ ...form, by: e.target.value.trim().toLowerCase() })
              }
            />
            <FieldDescription>
              Optional. Sent with each request so the link maker can tell who
              asked.
            </FieldDescription>
          </Field>
        </FieldGroup>
        {problem && (
          <Alert variant="destructive">
            <AlertDescription>{problem}</AlertDescription>
          </Alert>
        )}
        <DialogFooter>
          {links && (
            <Button
              variant="outline"
              disabled={busy}
              onClick={() => void save(null)}
            >
              Turn off
            </Button>
          )}
          <Button disabled={!ready || busy} onClick={() => void save(form)}>
            {busy && <Spinner data-icon="inline-start" />}
            Save
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
