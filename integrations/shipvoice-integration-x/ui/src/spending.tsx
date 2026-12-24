import {
  Alert,
  AlertDescription,
  AlertTitle,
  Button,
  Field,
  FieldContent,
  FieldDescription,
  FieldGroup,
  FieldLabel,
  Input,
  Switch,
} from "@shipvoice/sdk-ui/kit";
import { useEffect, useState } from "react";

import type { XAccount } from "./host.js";
import { useX } from "./parts.js";

// X bills cents and parts of one ($0.015 a post), so a tenth of a cent shows.
const dollars = (n: number): string =>
  n.toLocaleString("en-US", {
    style: "currency",
    currency: "USD",
    minimumFractionDigits: 2,
    maximumFractionDigits: 3,
  });

/** What the account may spend in a month, and its pause. */
export function Spending({
  connectionId,
  canChange,
}: {
  connectionId: string;
  canChange: boolean;
}) {
  const x = useX();
  const [settings, setSettings] = useState<XAccount | null>(null);
  const [cap, setCap] = useState("");
  const [note, setNote] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    let live = true;
    void x
      .account(connectionId)
      .then(({ account: found }) => {
        if (!live) return;
        setSettings(found);
        setCap(
          found?.monthly_cap_usd == null ? "" : String(found.monthly_cap_usd),
        );
      })
      .catch(
        () =>
          live &&
          setNote("The account could not be read. Try again in a moment."),
      );
    return () => {
      live = false;
    };
  }, [connectionId]);

  if (!settings) {
    return note ? (
      <p role="status" className="text-[13px] text-muted-foreground">
        {note}
      </p>
    ) : null;
  }

  const capValue = cap.trim() === "" ? null : Number(cap);
  const capBad =
    capValue !== null && (!Number.isFinite(capValue) || capValue < 0);
  const capChanged = capValue !== settings.monthly_cap_usd;

  async function save(monthly: number | null, paused?: boolean): Promise<void> {
    setBusy(true);
    setNote(null);
    try {
      const saved = await x.setSpending(connectionId, monthly, paused);
      setSettings(saved);
      setCap(
        saved.monthly_cap_usd == null ? "" : String(saved.monthly_cap_usd),
      );
    } catch {
      setNote("That was not saved. Try again in a moment.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <section aria-label="Spending on X" className="flex flex-col gap-4">
      {settings.state === "refused" && settings.problem ? (
        <Alert variant="destructive">
          <AlertTitle>X cannot send events here</AlertTitle>
          <AlertDescription>{settings.problem}</AlertDescription>
        </Alert>
      ) : (
        <FieldGroup>
          <Field orientation="horizontal">
            <FieldContent>
              <FieldLabel htmlFor="x-paused">Paused</FieldLabel>
              <FieldDescription>
                While paused, nothing goes out on this account: no replies,
                messages or posts. Scheduled posts wait until it is resumed.
              </FieldDescription>
            </FieldContent>
            <Switch
              id="x-paused"
              checked={settings.paused ?? false}
              onCheckedChange={(paused) =>
                void save(settings.monthly_cap_usd ?? null, paused)
              }
              disabled={!canChange || busy}
            />
          </Field>
          <Field data-invalid={capBad || undefined}>
            <FieldLabel htmlFor="x-cap">Monthly cap in US dollars</FieldLabel>
            <div className="flex items-center gap-2">
              <Input
                id="x-cap"
                inputMode="decimal"
                placeholder="No cap"
                value={cap}
                onChange={(e) => setCap(e.target.value)}
                disabled={!canChange || busy}
                aria-invalid={capBad || undefined}
                className="w-40"
              />
              <Button
                variant="outline"
                onClick={() => void save(capValue)}
                disabled={!canChange || busy || capBad || !capChanged}
              >
                Save cap
              </Button>
            </div>
            <FieldDescription>
              {dollars(settings.spent_this_month_usd)} spent on X this month. X
              bills each post and message; past the cap, nothing more goes out
              on X until next month. Empty is no cap. An image on a post is
              counted as one more post: X lists no price for it, so this is an
              estimate.
            </FieldDescription>
          </Field>
        </FieldGroup>
      )}
      {note && (
        <p role="status" className="text-[13px] text-muted-foreground">
          {note}
        </p>
      )}
    </section>
  );
}
