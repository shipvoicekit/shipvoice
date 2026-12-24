import {
  reasonOf,
  useHostActions,
  useToast,
  type ConnectProps,
} from "@shipvoice/sdk-ui";
import {
  Alert,
  AlertDescription,
  Button,
  CopyButton,
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  Field,
  FieldGroup,
  FieldLabel,
  Input,
} from "@shipvoice/sdk-ui/kit";
import { useState } from "react";

import type { GithubConnected } from "./host.js";

/** The address and the secret, shown once, with where to paste them. */
export function ConnectGithub({
  open,
  onOpenChange,
  replacing = false,
  onConnected,
}: ConnectProps) {
  const { github } = useHostActions();
  const toast = useToast();
  const [made, setMade] = useState<GithubConnected | null>(null);
  const [busy, setBusy] = useState(false);

  const close = (o: boolean): void => {
    onOpenChange(o);
    if (!o && made) {
      setMade(null);
      onConnected();
    }
  };

  const make = async (): Promise<void> => {
    if (!github) return;
    setBusy(true);
    try {
      setMade(await github.connect());
    } catch (e) {
      toast.error(reasonOf(e, "GitHub could not be connected. Try again."));
    } finally {
      setBusy(false);
    }
  };

  return (
    <Dialog open={open} onOpenChange={close}>
      <DialogContent className="sm:max-w-lg">
        <DialogHeader>
          <DialogTitle>
            {replacing ? "Replace the webhook secret" : "Connect GitHub"}
          </DialogTitle>
          <DialogDescription>
            {made
              ? "Copy both now. The secret is not shown again."
              : replacing
                ? "This makes a new address and secret. Deliveries to the old ones stop being accepted."
                : "No token is needed. You add a webhook to the repository, and each published release adds its notes to Knowledge."}
          </DialogDescription>
        </DialogHeader>
        {made ? (
          <FieldGroup>
            {made.problem && (
              <Alert>
                <AlertDescription>{made.problem}</AlertDescription>
              </Alert>
            )}
            <Field>
              <FieldLabel htmlFor="github-address">Payload URL</FieldLabel>
              <div className="flex gap-2">
                <Input
                  id="github-address"
                  readOnly
                  value={made.address}
                  className="font-mono"
                />
                <CopyButton text={made.address} label="Copy the payload URL" />
              </div>
            </Field>
            <Field>
              <FieldLabel htmlFor="github-secret">Secret</FieldLabel>
              <div className="flex gap-2">
                <Input
                  id="github-secret"
                  readOnly
                  value={made.secret}
                  className="font-mono"
                />
                <CopyButton text={made.secret} label="Copy the secret" />
              </div>
            </Field>
            <ol className="flex list-decimal flex-col gap-1.5 pl-5 text-[14px] text-muted-foreground">
              <li>
                In GitHub, open the repository, then Settings, Webhooks, Add
                webhook.
              </li>
              <li>
                Paste the payload URL and the secret. Content type:
                application/json.
              </li>
              <li>
                Pick "Let me select individual events", tick Releases only, and
                save.
              </li>
            </ol>
          </FieldGroup>
        ) : null}
        <DialogFooter>
          {made ? (
            <Button onClick={() => close(false)}>Done</Button>
          ) : (
            <>
              <Button variant="outline" onClick={() => close(false)}>
                Cancel
              </Button>
              <Button onClick={() => void make()} disabled={busy}>
                {replacing ? "Replace secret" : "Connect"}
              </Button>
            </>
          )}
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
