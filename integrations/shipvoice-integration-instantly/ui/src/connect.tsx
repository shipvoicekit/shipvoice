/** Instantly's API key: tested with Instantly, then kept by the host. */
import { useHostActions } from "@shipvoice/sdk-ui";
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
  Spinner,
} from "@shipvoice/sdk-ui/kit";
import { useState } from "react";

import type { InstantlyAccount, InstantlyTest } from "./host.js";

export function ConnectDialog({
  open,
  keyLast4,
  onOpenChange,
  onSaved,
}: {
  open: boolean;
  keyLast4: string | null;
  onOpenChange: (open: boolean) => void;
  onSaved: (state: InstantlyAccount) => void;
}) {
  const api = useHostActions().instantly;
  const [key, setKey] = useState("");
  const [busy, setBusy] = useState<"test" | "save" | null>(null);
  const [tested, setTested] = useState<InstantlyTest | null>(null);
  const [refused, setRefused] = useState<string | null>(null);

  function close(next: boolean): void {
    if (busy) return;
    if (!next) {
      setKey("");
      setTested(null);
      setRefused(null);
    }
    onOpenChange(next);
  }

  async function test(): Promise<void> {
    if (!api) return;
    setBusy("test");
    setRefused(null);
    try {
      setTested(await api.test(key.trim()));
    } catch (e) {
      setRefused(
        e instanceof Error ? e.message : "Instantly could not be reached.",
      );
    } finally {
      setBusy(null);
    }
  }

  async function save(): Promise<void> {
    if (!api) return;
    setBusy("save");
    setRefused(null);
    try {
      const state = await api.saveKey(key.trim());
      setKey("");
      setTested(null);
      onSaved(state);
    } catch (e) {
      setRefused(e instanceof Error ? e.message : "The key was not kept.");
    } finally {
      setBusy(null);
    }
  }

  return (
    <Dialog open={open} onOpenChange={close}>
      <DialogContent className="sm:max-w-lg">
        <DialogHeader>
          <DialogTitle>
            {keyLast4 ? "Change the API key" : "Connect Instantly"}
          </DialogTitle>
          <DialogDescription>
            Paste an API key from Instantly, under Settings, Integrations, API
            keys. Give it all scopes. It is checked with Instantly first, then
            kept sealed and never shown again.
          </DialogDescription>
        </DialogHeader>
        <FieldGroup>
          <Field data-invalid={refused ? true : undefined}>
            <FieldLabel htmlFor="instantly-key">API key</FieldLabel>
            <Input
              id="instantly-key"
              type="password"
              autoComplete="off"
              spellCheck={false}
              value={key}
              placeholder={keyLast4 ? `Ends in ${keyLast4}` : undefined}
              aria-invalid={refused ? true : undefined}
              onChange={(e) => {
                setKey(e.target.value);
                setTested(null);
                setRefused(null);
              }}
            />
            {tested && (
              <FieldDescription>
                {tested.ok && tested.mailboxes != null
                  ? `Instantly took it. The workspace has ${tested.mailboxes} sending ${tested.mailboxes === 1 ? "mailbox" : "mailboxes"}.`
                  : tested.message}
              </FieldDescription>
            )}
          </Field>
        </FieldGroup>
        {refused && (
          <Alert variant="destructive">
            <AlertDescription>{refused}</AlertDescription>
          </Alert>
        )}
        <DialogFooter>
          <Button
            variant="outline"
            disabled={!key.trim() || busy !== null}
            onClick={() => void test()}
          >
            {busy === "test" && <Spinner data-icon="inline-start" />}
            Test
          </Button>
          <Button
            disabled={!key.trim() || busy !== null}
            onClick={() => void save()}
          >
            {busy === "save" && <Spinner data-icon="inline-start" />}
            Save
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
