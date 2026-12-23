import {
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

import type { TregState, TregTest } from "./host.js";
import { useTreg } from "./parts.js";

export function ConnectDialog({
  open,
  tokenLast4,
  onOpenChange,
  onSaved,
}: {
  open: boolean;
  tokenLast4: string | null;
  onOpenChange: (open: boolean) => void;
  onSaved: (state: TregState) => void;
}) {
  const treg = useTreg();
  const [token, setToken] = useState("");
  const [busy, setBusy] = useState<"test" | "save" | null>(null);
  const [tested, setTested] = useState<TregTest | null>(null);
  const [refused, setRefused] = useState<string | null>(null);

  function close(next: boolean): void {
    if (busy) return;
    if (!next) {
      setToken("");
      setTested(null);
      setRefused(null);
    }
    onOpenChange(next);
  }

  async function test(): Promise<void> {
    setBusy("test");
    setRefused(null);
    try {
      setTested(await treg.test(token.trim()));
    } catch (e) {
      setRefused(e instanceof Error ? e.message : "Treg could not be reached.");
    } finally {
      setBusy(null);
    }
  }

  async function save(): Promise<void> {
    setBusy("save");
    setRefused(null);
    try {
      const state = await treg.saveToken(token.trim());
      setToken("");
      setTested(null);
      onSaved(state);
    } catch (e) {
      setRefused(e instanceof Error ? e.message : "The token was not kept.");
    } finally {
      setBusy(null);
    }
  }

  return (
    <Dialog open={open} onOpenChange={close}>
      <DialogContent className="sm:max-w-lg">
        <DialogHeader>
          <DialogTitle>
            {tokenLast4 ? "Change the team token" : "Connect Treg"}
          </DialogTitle>
          <DialogDescription>
            Paste a team token from Treg&apos;s dashboard, under API keys. Calls
            bill that team. It is checked with Treg first, then kept sealed and
            never shown again.
          </DialogDescription>
        </DialogHeader>
        <FieldGroup>
          <Field data-invalid={refused ? true : undefined}>
            <FieldLabel htmlFor="treg-token">Team token</FieldLabel>
            <Input
              id="treg-token"
              type="password"
              autoComplete="off"
              spellCheck={false}
              value={token}
              placeholder={tokenLast4 ? `Ends in ${tokenLast4}` : undefined}
              aria-invalid={refused ? true : undefined}
              onChange={(e) => {
                setToken(e.target.value);
                setTested(null);
                setRefused(null);
              }}
            />
            {(tested ?? refused) && (
              <FieldDescription>{refused ?? tested?.message}</FieldDescription>
            )}
          </Field>
        </FieldGroup>
        <DialogFooter>
          <Button
            variant="outline"
            disabled={busy !== null || !token.trim()}
            onClick={() => void test()}
          >
            {busy === "test" && <Spinner data-icon="inline-start" />}
            Test
          </Button>
          <Button
            disabled={busy !== null || !token.trim()}
            onClick={() => void save()}
          >
            {busy === "save" && <Spinner data-icon="inline-start" />}
            Save token
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
