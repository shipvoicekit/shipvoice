import { useToast } from "@shipvoice/sdk-ui";
import {
  Button,
  Field,
  FieldContent,
  FieldDescription,
  FieldGroup,
  FieldLabel,
  FieldSet,
  FieldLegend,
  InputGroup,
  InputGroupAddon,
  InputGroupInput,
  Spinner,
  Switch,
} from "@shipvoice/sdk-ui/kit";
import { useState } from "react";

import type { TregState } from "./host.js";
import { USES, usd, useTreg } from "./parts.js";

export function SettingsTab({
  projectName,
  state,
  onSaved,
  busy,
  act,
  onChangeToken,
  onDisconnect,
}: {
  projectName: string;
  state: TregState;
  onSaved: (s: TregState) => void;
  busy: string | null;
  act: (key: string, run: () => Promise<void>, failed: string) => Promise<void>;
  onChangeToken: () => void;
  onDisconnect: () => void;
}) {
  const treg = useTreg();
  const toast = useToast();
  const settings = state.settings;
  const [perCall, setPerCall] = useState(String(settings.per_call_cap_usd));
  const [daily, setDaily] = useState(
    settings.daily_cap_usd === null ? "" : String(settings.daily_cap_usd),
  );
  const [uses, setUses] = useState(settings.uses);

  const perCallN = Number(perCall);
  const dailyN = daily.trim() === "" ? null : Number(daily);
  const badPerCall = !(perCallN > 0);
  const badDaily = dailyN !== null && !(dailyN > 0);
  const changed =
    perCallN !== settings.per_call_cap_usd ||
    dailyN !== settings.daily_cap_usd ||
    USES.some((u) => uses[u.id] !== settings.uses[u.id]);

  const save = (): Promise<void> =>
    act(
      "settings",
      async () => {
        onSaved(
          await treg.saveSettings({
            per_call_cap_usd: perCallN,
            daily_cap_usd: dailyN,
            uses,
          }),
        );
        toast.success("Treg's settings were saved.");
      },
      "The settings were not saved.",
    );

  return (
    <form
      className="flex max-w-xl flex-col gap-8"
      onSubmit={(e) => {
        e.preventDefault();
        void save();
      }}
    >
      <FieldSet>
        <FieldLegend>Treg account</FieldLegend>
        <FieldDescription>
          {projectName}&apos;s own Treg team. Every call bills its balance.
        </FieldDescription>
        <div className="flex flex-wrap items-center gap-x-4 gap-y-3 rounded-[18px] px-5 py-4 ring-1 ring-black/[.06]">
          <div className="flex min-w-48 flex-1 flex-col gap-0.5">
            <span className="font-medium">Team token</span>
            <span className="text-[13px] text-muted-foreground tabular-nums">
              {state.token_last4 ? `Ends in ${state.token_last4}` : "Not set"}
              {state.balance_usd !== null && `, ${usd(state.balance_usd)} left`}
            </span>
          </div>
          <div className="flex gap-2">
            <Button
              type="button"
              variant="outline"
              size="sm"
              onClick={onChangeToken}
            >
              Change token
            </Button>
            <Button
              type="button"
              variant="ghost"
              size="sm"
              onClick={onDisconnect}
            >
              Disconnect
            </Button>
          </div>
        </div>
        <FieldDescription>
          Top up the balance in{" "}
          <a
            href="https://treg.to"
            target="_blank"
            rel="noreferrer"
            className="underline underline-offset-4"
          >
            Treg&apos;s dashboard
          </a>
          .
        </FieldDescription>
      </FieldSet>

      <FieldSet>
        <FieldLegend>Spending limits</FieldLegend>
        <FieldGroup>
          <Field data-invalid={badPerCall || undefined}>
            <FieldLabel htmlFor="treg-per-call">
              Most one call may cost
            </FieldLabel>
            <InputGroup>
              <InputGroupAddon>$</InputGroupAddon>
              <InputGroupInput
                id="treg-per-call"
                inputMode="decimal"
                value={perCall}
                aria-invalid={badPerCall || undefined}
                onChange={(e) => setPerCall(e.target.value)}
              />
            </InputGroup>
            <FieldDescription>
              Sent to Treg with each call. A tool that would cost more is not
              called.
            </FieldDescription>
          </Field>
          <Field data-invalid={badDaily || undefined}>
            <FieldLabel htmlFor="treg-daily">Daily cap</FieldLabel>
            <InputGroup>
              <InputGroupAddon>$</InputGroupAddon>
              <InputGroupInput
                id="treg-daily"
                inputMode="decimal"
                placeholder="No cap"
                value={daily}
                aria-invalid={badDaily || undefined}
                onChange={(e) => setDaily(e.target.value)}
              />
            </InputGroup>
            <FieldDescription>
              Once today&apos;s calls reach it, Treg is not called again until
              midnight UTC.
            </FieldDescription>
          </Field>
        </FieldGroup>
      </FieldSet>

      <FieldSet>
        <FieldLegend>What may use Treg</FieldLegend>
        <FieldGroup className="gap-4">
          {USES.map((u) => (
            <Field key={u.id} orientation="horizontal">
              <FieldContent>
                <FieldLabel htmlFor={`treg-use-${u.id}`}>{u.label}</FieldLabel>
                <FieldDescription>{u.does}</FieldDescription>
              </FieldContent>
              <Switch
                id={`treg-use-${u.id}`}
                checked={uses[u.id]}
                onCheckedChange={(on) => setUses({ ...uses, [u.id]: on })}
              />
            </Field>
          ))}
        </FieldGroup>
      </FieldSet>

      <div>
        <Button
          type="submit"
          disabled={!changed || badPerCall || badDaily || busy !== null}
        >
          {busy === "settings" && <Spinner data-icon="inline-start" />}
          Save changes
        </Button>
      </div>
    </form>
  );
}
