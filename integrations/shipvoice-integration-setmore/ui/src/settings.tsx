import { useCanChange, useHostApi, useToast } from "@shipvoice/sdk-ui";
import {
  Alert,
  AlertDescription,
  AlertTitle,
  Button,
  Field,
  FieldDescription,
  FieldLabel,
  Input,
  Select,
  SelectContent,
  SelectGroup,
  SelectItem,
  SelectTrigger,
  SelectValue,
  Skeleton,
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@shipvoice/sdk-ui/kit";
import { useEffect, useState } from "react";

/** What an agent does with a service on a call. */
export type Offer = "book" | "link" | "off";

/** One of the account's services, as Setmore has it. */
export interface Service {
  id: string;
  title: string;
  minutes: number;
  cost: number;
  currency: string;
  /** Who does it. */
  people: string[];
  offer: Offer;
}

/** What the Python half's '/settings' route answers. */
export interface Settings {
  services: Service[];
  /** The page agents send for a service that is not booked on the call. */
  booking_page: string;
  /** What needs attention, in plain words. */
  problem: string | null;
  /** Why the last change was not made, when it was not. */
  refused: string | null;
}

/** What '/settings' takes: either or both. */
export interface SettingsChange {
  service?: { id: string; offer: Offer };
  booking_page?: string;
}

const OFFERS: { value: Offer; label: string }[] = [
  { value: "book", label: "Book it" },
  { value: "link", label: "Send link" },
  { value: "off", label: "Don't offer" },
];

/** More services than this, and the list can be searched. */
const FEW = 8;

function price({ cost, currency }: Service): string {
  if (!cost) return "Free";
  const digits = Number.isInteger(cost) ? 0 : 2;
  const style = currency ? { style: "currency", currency } : {};
  return new Intl.NumberFormat(undefined, {
    ...style,
    currencyDisplay: "narrowSymbol",
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  } as Intl.NumberFormatOptions).format(cost);
}

/** The settings, above the account the console draws. */
export function SettingsPanel() {
  const api = useHostApi();
  const toast = useToast();
  const canChange = useCanChange();
  const [settings, setSettings] = useState<Settings | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [page, setPage] = useState("");
  const [saving, setSaving] = useState(false);
  const [query, setQuery] = useState("");

  useEffect(() => {
    let live = true;
    api.get<Settings>("/settings").then(
      (s) => {
        if (!live) return;
        setSettings(s);
        setPage(s.booking_page);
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
        <AlertTitle>Could not read Setmore&apos;s settings</AlertTitle>
        <AlertDescription>{error}</AlertDescription>
      </Alert>
    );
  }
  if (!settings) {
    return <Skeleton aria-busy="true" className="h-64 w-full rounded-[22px]" />;
  }

  async function change(next: SettingsChange, said: string): Promise<void> {
    setSaving(true);
    try {
      const saved = await api.post<Settings>("/settings", next);
      setSettings(saved);
      if (saved.refused) toast.error(saved.refused);
      else toast.success(said);
    } catch (e) {
      toast.error(e instanceof Error ? e.message : "That was not changed.");
    } finally {
      setSaving(false);
    }
  }

  const changed = page.trim() !== settings.booking_page;
  const wanted = query.trim().toLowerCase();
  const listed = settings.services.filter((s) =>
    `${s.title} ${s.people.join(" ")}`.toLowerCase().includes(wanted),
  );

  return (
    <div className="flex flex-col gap-4">
      {settings.problem && (
        <Alert variant="destructive">
          <AlertDescription>{settings.problem}</AlertDescription>
        </Alert>
      )}
      <section className="flex flex-col gap-4 rounded-[22px] bg-background p-5 ring-1 ring-black/[.06]">
        <h3 className="text-[15px] font-semibold">Services</h3>
        {settings.services.length > FEW && (
          <Input
            type="search"
            aria-label="Search services"
            placeholder="Search services"
            className="max-w-sm"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
          />
        )}
        <Table aria-label="Services">
          <TableHeader>
            <TableRow>
              <TableHead>Service</TableHead>
              <TableHead className="max-md:hidden">With</TableHead>
              <TableHead className="max-md:hidden">Length</TableHead>
              <TableHead className="max-md:hidden">Price</TableHead>
              <TableHead>On a call</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {listed.map((s) => (
              <TableRow key={s.id}>
                <TableCell className="whitespace-normal">
                  <span className="font-medium">{s.title}</span>
                  <span className="block text-[13px] text-muted-foreground md:hidden">
                    {s.people.join(", ")}
                  </span>
                  <span className="block text-[13px] text-muted-foreground md:hidden">
                    {`${s.minutes} min, ${price(s)}`}
                  </span>
                </TableCell>
                <TableCell className="whitespace-normal max-md:hidden">
                  {s.people.join(", ")}
                </TableCell>
                <TableCell className="tabular-nums max-md:hidden">
                  {`${s.minutes} min`}
                </TableCell>
                <TableCell className="tabular-nums max-md:hidden">
                  {price(s)}
                </TableCell>
                <TableCell>
                  <Select
                    disabled={!canChange || saving}
                    value={s.offer}
                    onValueChange={(offer) =>
                      void change(
                        { service: { id: s.id, offer: offer as Offer } },
                        "Saved.",
                      )
                    }
                  >
                    <SelectTrigger aria-label={s.title} className="w-36">
                      <SelectValue />
                    </SelectTrigger>
                    <SelectContent>
                      <SelectGroup>
                        {OFFERS.map((o) => (
                          <SelectItem key={o.value} value={o.value}>
                            {o.label}
                          </SelectItem>
                        ))}
                      </SelectGroup>
                    </SelectContent>
                  </Select>
                </TableCell>
              </TableRow>
            ))}
            {settings.services.length > 0 && listed.length === 0 && (
              <TableRow>
                <TableCell colSpan={5} className="text-muted-foreground">
                  No service matches.
                </TableCell>
              </TableRow>
            )}
          </TableBody>
        </Table>
        <form
          onSubmit={(e) => {
            e.preventDefault();
            if (changed)
              void change({ booking_page: page.trim() }, "The page was saved.");
          }}
        >
          <Field>
            <FieldLabel htmlFor="setmore-booking-page">Booking page</FieldLabel>
            <div className="flex gap-2">
              <Input
                id="setmore-booking-page"
                type="url"
                className="min-w-0 flex-1"
                placeholder="https://yourname.setmore.com"
                value={page}
                disabled={!canChange}
                onChange={(e) => setPage(e.target.value)}
              />
              {changed && (
                <Button type="submit" disabled={saving}>
                  Save
                </Button>
              )}
            </div>
            <FieldDescription>
              Agents email this for services set to Send link.
            </FieldDescription>
          </Field>
        </form>
      </section>
    </div>
  );
}
