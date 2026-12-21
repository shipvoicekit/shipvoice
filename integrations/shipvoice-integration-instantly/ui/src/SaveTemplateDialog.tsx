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
  FieldContent,
  FieldDescription,
  FieldGroup,
  FieldLabel,
  Input,
  Spinner,
  Switch,
} from "@shipvoice/sdk-ui/kit";
import { useToast } from "@shipvoice/sdk-ui";
import { usePro, type InstantlyStep } from "./pro.js";
import { useState } from "react";
/**
 * Keep a campaign's sequence as a template (phase 139): every step, its waits
 * and versions, and the send window, under a name. For this client, or for
 * every client of the agency, which only an Admin or a Builder may save.
 */

export function SaveTemplateDialog({
  projectId,
  name: suggested,
  steps,
  days,
  from,
  to,
  open,
  onOpenChange,
}: {
  projectId: string;
  /** The campaign's name, offered as the template's. */
  name: string;
  steps: InstantlyStep[];
  days: number[];
  from: string;
  to: string;
  open: boolean;
  onOpenChange: (open: boolean) => void;
}): React.JSX.Element {
  const toast = useToast();
  const { saveEmailTemplate } = usePro();
  const [name, setName] = useState(suggested);
  const [agency, setAgency] = useState(false);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const emails = steps.length === 1 ? "1 email" : `${steps.length} emails`;

  async function save(): Promise<void> {
    setBusy(true);
    setProblem(null);
    try {
      const kept = await saveEmailTemplate(projectId, {
        name: name.trim(),
        steps,
        agency,
        days,
        from,
        to,
      });
      toast.success(`${kept.name} is saved as a template.`);
      setBusy(false);
      onOpenChange(false);
    } catch (e) {
      setProblem(
        e instanceof Error ? e.message : "The template was not saved.",
      );
      setBusy(false);
    }
  }

  return (
    <Dialog open={open} onOpenChange={(o) => !busy && onOpenChange(o)}>
      <DialogContent className="sm:max-w-md">
        <DialogHeader>
          <DialogTitle>Save as template</DialogTitle>
          <DialogDescription>
            Keeps the {emails}, their waits and the send window, to start the
            next campaign from.
          </DialogDescription>
        </DialogHeader>
        <FieldGroup>
          <Field>
            <FieldLabel htmlFor="template-name">Name</FieldLabel>
            <Input
              id="template-name"
              value={name}
              onChange={(e) => setName(e.target.value)}
            />
          </Field>
          <Field orientation="horizontal">
            <FieldContent>
              <FieldLabel htmlFor="template-agency">
                For every client
              </FieldLabel>
              <FieldDescription>
                Off, only this client sees it.
              </FieldDescription>
            </FieldContent>
            <Switch
              id="template-agency"
              checked={agency}
              onCheckedChange={setAgency}
            />
          </Field>
        </FieldGroup>
        {problem && (
          <Alert variant="destructive">
            <AlertDescription>{problem}</AlertDescription>
          </Alert>
        )}
        <DialogFooter>
          <Button disabled={!name.trim() || busy} onClick={() => void save()}>
            {busy && <Spinner data-icon="inline-start" />}
            Save template
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
