/**
 * Buy a number on a connected carrier account: the page's Buy a number tab.
 *
 * Search is free: country, type, area code or digits it contains, and whether
 * it must carry voice or texts. Each result shows what it can carry and its
 * monthly price. Buying is not free: a confirm step says the number, the
 * price, the account and that the carrier charges it now. One idempotency key
 * is made when that step opens, so a double press buys once. The Control
 * Plane quotes the price again and refuses if it moved.
 */
import { CircleAlert, LoaderCircle } from "lucide-react";
import { useState } from "react";

import { useCanChange } from "@shipvoice/sdk-ui";
import {
  Button,
  Checkbox,
  Input,
  Label,
  Segments,
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
  Step,
  ToggleGroupItem,
} from "@shipvoice/sdk-ui/kit";

import type { NumberOffer, NumberType } from "./host.js";
import {
  Capabilities,
  formatPhone,
  monthly,
  smsWarning,
  useTwilio,
} from "./parts.js";

const FORM = {
  input: "h-9 rounded-lg px-3 text-[14px] md:text-[14px]",
  mono: "h-9 rounded-lg px-3 font-mono text-[13px] md:text-[13px]",
  hint: "text-[13px] text-muted-foreground",
};

const COUNTRIES = [
  { value: "US", label: "United States" },
  { value: "CA", label: "Canada" },
  { value: "GB", label: "United Kingdom" },
  { value: "AU", label: "Australia" },
];

function Problem({ text }: { text: string }) {
  return (
    <p
      role="alert"
      className="flex items-start gap-2 rounded-lg bg-destructive/10 px-3 py-2.5 text-[13px] leading-snug text-destructive"
    >
      <CircleAlert aria-hidden="true" className="mt-px size-4 flex-none" />
      <span>{text}</span>
    </p>
  );
}

export function BuyNumber() {
  const { account, accountName, twilio } = useTwilio();
  // Buying is the Admin's alone; anyone who builds may search.
  const canBuy = useCanChange();
  const [country, setCountry] = useState("US");
  const [kind, setKind] = useState<NumberType>("local");
  const [areaCode, setAreaCode] = useState("");
  const [contains, setContains] = useState("");
  const [voice, setVoice] = useState(true);
  const [sms, setSms] = useState(false);
  const [offers, setOffers] = useState<NumberOffer[] | null>(null);
  const [picked, setPicked] = useState<{
    offer: NumberOffer;
    key: string;
  } | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [busy, setBusy] = useState<"search" | "buy" | null>(null);
  const [bought, setBought] = useState<string | null>(null);

  async function search(): Promise<void> {
    setBusy("search");
    setProblem(null);
    try {
      setOffers(
        await twilio.search(account, {
          country,
          type: kind,
          area_code: areaCode.trim(),
          contains: contains.trim(),
          voice,
          sms,
        }),
      );
    } catch (e) {
      setProblem((e as Error).message);
    } finally {
      setBusy(null);
    }
  }

  async function buy(): Promise<void> {
    if (!picked) return;
    setBusy("buy");
    setProblem(null);
    try {
      const done = await twilio.buy(account, picked.offer, picked.key);
      setBought(done.number);
    } catch (e) {
      setProblem((e as Error).message);
    } finally {
      setBusy(null);
    }
  }

  const spinner = (what: typeof busy) =>
    busy === what ? (
      <LoaderCircle aria-hidden="true" className="animate-spin" />
    ) : null;

  function again(): void {
    setBought(null);
    setPicked(null);
    setOffers(null);
  }

  return (
    <div className="flex max-w-2xl flex-col gap-6 rounded-[22px] bg-background p-5 ring-1 ring-black/[.06]">
      <p className="text-[13px] leading-snug text-muted-foreground">
        On Twilio account {accountName}. Searching is free; buying is charged to
        that account by Twilio.{canBuy ? "" : " Only the Admin can buy."}
      </p>

      {bought ? (
        <div className="flex flex-col gap-4">
          <p
            role="status"
            className="rounded-lg bg-success-soft px-3 py-2.5 text-[13px] text-success"
          >
            {formatPhone(bought)} is yours on Twilio account {accountName}. It
            answers nothing until it is wired to an agent in Settings,
            Telephony.
          </p>
          <div className="flex justify-end">
            <Button variant="outline" onClick={again}>
              Buy another
            </Button>
          </div>
        </div>
      ) : picked ? (
        <div className="flex flex-col gap-5">
          <p className="text-[15px] leading-snug">
            Buy{" "}
            <span className="font-semibold tabular-nums">
              {formatPhone(picked.offer.number)}
            </span>{" "}
            for {monthly(picked.offer.monthly_price, picked.offer.currency)} on
            Twilio account {accountName}? Charged to your Twilio account now.
          </p>
          {picked.offer.requirement && (
            <p className={FORM.hint}>{picked.offer.requirement}</p>
          )}
          {problem && <Problem text={problem} />}
          <div className="flex justify-end gap-2">
            <Button
              variant="ghost"
              onClick={() => {
                setPicked(null);
                setProblem(null);
              }}
              disabled={busy !== null}
            >
              Back
            </Button>
            <Button onClick={buy} disabled={busy !== null}>
              {spinner("buy")}
              Buy number
            </Button>
          </div>
        </div>
      ) : (
        <form
          className="flex min-w-0 flex-col gap-7"
          onSubmit={(e) => {
            e.preventDefault();
            void search();
          }}
        >
          <div className="grid gap-7 sm:grid-cols-2">
            <Step title="Country">
              <Select value={country} onValueChange={setCountry}>
                <SelectTrigger aria-label="Country" className={FORM.input}>
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  {COUNTRIES.map((c) => (
                    <SelectItem key={c.value} value={c.value}>
                      {c.label}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </Step>
            <Step title="Type">
              <Segments
                className="[&>button]:text-[13px]"
                type="single"
                aria-label="Type"
                value={kind}
                onValueChange={(v) => v && setKind(v as NumberType)}
              >
                <ToggleGroupItem value="local" className="px-3">
                  Local
                </ToggleGroupItem>
                <ToggleGroupItem value="toll_free" className="px-3">
                  Toll free
                </ToggleGroupItem>
                <ToggleGroupItem value="mobile" className="px-3">
                  Mobile
                </ToggleGroupItem>
              </Segments>
            </Step>
            <Step title="Area code (optional)">
              <Input
                aria-label="Area code"
                inputMode="numeric"
                placeholder="416"
                value={areaCode}
                onChange={(e) => setAreaCode(e.target.value)}
                className={FORM.mono}
              />
            </Step>
            <Step title="Contains (optional)">
              <Input
                aria-label="Contains"
                inputMode="numeric"
                placeholder="5555"
                value={contains}
                onChange={(e) => setContains(e.target.value)}
                className={FORM.mono}
              />
            </Step>
          </div>
          <div className="flex items-center gap-5">
            <Label className="flex items-center gap-2 text-[13px] font-normal">
              <Checkbox
                checked={voice}
                onCheckedChange={(v) => setVoice(v === true)}
              />
              Voice
            </Label>
            <Label className="flex items-center gap-2 text-[13px] font-normal">
              <Checkbox
                checked={sms}
                onCheckedChange={(v) => setSms(v === true)}
              />
              SMS
            </Label>
            <Button
              type="submit"
              variant="outline"
              className="ml-auto"
              disabled={busy !== null}
            >
              {spinner("search")}
              Search
            </Button>
          </div>
          {problem && <Problem text={problem} />}
          {offers !== null &&
            (offers.length === 0 ? (
              <p className={FORM.hint}>
                Nothing matches. Try another area code or fewer digits.
              </p>
            ) : (
              <ul
                aria-label="Numbers for sale"
                className="flex max-h-72 flex-col divide-y divide-border overflow-y-auto rounded-[16px] ring-1 ring-border"
              >
                {offers.map((o) => {
                  const warning = smsWarning(o);
                  return (
                    <li
                      key={o.number}
                      className="flex flex-wrap items-center gap-x-3 gap-y-1.5 px-4 py-3"
                    >
                      <span className="flex min-w-0 flex-1 flex-col gap-1">
                        <span className="text-[14px] font-medium tabular-nums">
                          {formatPhone(o.number)}
                        </span>
                        <span className="text-[12px] text-muted-foreground">
                          {[o.locality, monthly(o.monthly_price, o.currency)]
                            .filter(Boolean)
                            .join(" · ")}
                        </span>
                        <Capabilities voice={o.voice} sms={o.sms} mms={o.mms} />
                        {warning && (
                          <span className="text-[12px] text-muted-foreground">
                            {warning}
                          </span>
                        )}
                        {o.requirement && (
                          <span className="text-[12px] text-muted-foreground">
                            {o.requirement}
                          </span>
                        )}
                      </span>
                      <Button
                        type="button"
                        size="sm"
                        variant="outline"
                        disabled={!o.monthly_price || !canBuy}
                        onClick={() =>
                          setPicked({ offer: o, key: crypto.randomUUID() })
                        }
                      >
                        Buy
                      </Button>
                    </li>
                  );
                })}
              </ul>
            ))}
        </form>
      )}
    </div>
  );
}
