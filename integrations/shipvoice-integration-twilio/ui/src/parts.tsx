/** What the two tabs share: how a number, its price and what it carries read. */
import { useConnection, useHostActions } from "@shipvoice/sdk-ui";
import { Chip } from "@shipvoice/sdk-ui/kit";

import type { TwilioActions } from "./host.js";

export const PANEL = "rounded-[22px] bg-background p-5 ring-1 ring-black/[.06]";

/** The account the page is open on, and what the host does with it. */
export function useTwilio(): {
  account: string;
  accountName: string;
  twilio: TwilioActions;
} {
  const connection = useConnection();
  const { twilio } = useHostActions();
  if (!twilio || !connection) throw new Error("This tab needs ShipVoice Pro.");
  return { account: connection.id, accountName: connection.name, twilio };
}

/** An E.164 number grouped for reading; only North American ones, whose grouping is known. */
export function formatPhone(value: string): string {
  const m = /^\+1(\d{3})(\d{3})(\d{4})$/.exec(value);
  return m ? `+1 ${m[1]} ${m[2]} ${m[3]}` : value;
}

export const NUMBER_TYPE: Record<string, string> = {
  local: "Local",
  toll_free: "Toll free",
  mobile: "Mobile",
};

/** What a number can carry: Voice, SMS, MMS, each a chip, absent when it cannot. */
export function Capabilities({
  voice,
  sms,
  mms,
}: {
  voice: boolean;
  sms: boolean;
  mms: boolean;
}) {
  const on = [voice && "Voice", sms && "SMS", mms && "MMS"].filter(
    Boolean,
  ) as string[];
  return (
    <span className="flex flex-wrap gap-1">
      {on.length ? (
        on.map((c) => (
          <Chip key={c} variant="caption" color="soft">
            {c}
          </Chip>
        ))
      ) : (
        <span className="text-[12px] text-muted-foreground">None set up</span>
      )}
    </span>
  );
}

/** What has to happen before texts from this number reach anyone, or null. */
export function smsWarning(n: {
  country: string;
  type: string;
  sms: boolean;
}): string | null {
  if (!n.sms || n.country !== "US") return null;
  if (n.type === "toll_free") return "Needs toll free verification.";
  if (n.type === "local")
    return "Texts need A2P 10DLC registration before they deliver.";
  return null;
}

/** The price alone, for a column already headed Monthly. */
export function price(
  amount: string | null | undefined,
  currency: string | null | undefined,
): string {
  if (!amount) return "Not quoted";
  const symbol =
    currency === "USD"
      ? "US$"
      : currency === "CAD"
        ? "CA$"
        : `${currency ?? ""} `;
  return `${symbol}${amount}`;
}

export function monthly(
  amount: string | null | undefined,
  currency: string | null | undefined,
): string {
  return amount
    ? `${price(amount, currency)} a month`
    : price(amount, currency);
}
