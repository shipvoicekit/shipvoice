import { useToast } from "@shipvoice/sdk-ui";
import {
  Alert,
  AlertAction,
  AlertDescription,
  AlertTitle,
  Button,
  Field,
  FieldContent,
  FieldDescription,
  FieldGroup,
  FieldLabel,
  Input,
  Spinner,
  Switch,
  Textarea,
  ToggleGroup,
  ToggleGroupItem,
} from "@shipvoice/sdk-ui/kit";
import { Plus, Trash2 } from "lucide-react";
import { useState, type ReactNode } from "react";

import type { XAccount } from "./host.js";
import { useX } from "./parts.js";
import {
  MAX_TIMES,
  postingFrom,
  postingTo,
  type PostingSettings,
} from "./marketing-config.js";

const DAYS = [
  { value: 0, short: "Mon", long: "Monday" },
  { value: 1, short: "Tue", long: "Tuesday" },
  { value: 2, short: "Wed", long: "Wednesday" },
  { value: 3, short: "Thu", long: "Thursday" },
  { value: 4, short: "Fri", long: "Friday" },
  { value: 5, short: "Sat", long: "Saturday" },
  { value: 6, short: "Sun", long: "Sunday" },
];

export function Marketing({
  account,
  aiOn,
  canChange,
  onSaved,
}: {
  account: XAccount;
  /** Whether AI drafting is on for whoever connected the account. */
  aiOn: boolean | null;
  /** Builds or owns: changes the brief. */
  canChange: boolean;
  onSaved: (next: XAccount) => void;
}) {
  const x = useX();
  const toast = useToast();
  const [opened, setOpened] = useState<PostingSettings>(() =>
    postingFrom(account.marketing),
  );
  const [value, setValue] = useState<PostingSettings>(opened);
  const [busy, setBusy] = useState(false);
  const set = (patch: Partial<PostingSettings>): void =>
    setValue({ ...value, ...patch });
  const times = value.times;
  const dirty =
    JSON.stringify(postingTo(value)) !== JSON.stringify(postingTo(opened));
  const handle = account.username ? `@${account.username}` : "this account";

  async function save(): Promise<void> {
    setBusy(true);
    try {
      const saved = await x.setMarketing(
        account.connection_id,
        postingTo(value),
      );
      const next = postingFrom(saved.marketing);
      setOpened(next);
      setValue(next);
      onSaved(saved);
      toast.success(
        saved.marketing
          ? "Saved. AI posts from this brief."
          : "Posting is off.",
      );
    } catch (e) {
      toast.error(
        "That was not saved",
        e instanceof Error ? e.message : "Try it again.",
      );
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="flex max-w-3xl flex-col gap-4">
      {aiOn === false && (
        <Alert>
          <AlertTitle>Turn on AI to draft posts</AlertTitle>
          <AlertDescription>
            AI drafts every post and reply on {handle}, as the person who
            connected it. It is off for them, so nothing is drafted.
          </AlertDescription>
          {x.openAi && (
            <AlertAction>
              <Button variant="outline" size="sm" onClick={x.openAi}>
                Your ShipVoice AI
              </Button>
            </AlertAction>
          )}
        </Alert>
      )}
      <Card
        title="Marketing brief"
        hint={`What AI posts on ${handle}, when and how often. Every post waits for a person.`}
        action={
          <Switch
            aria-label="Post on X"
            checked={value.on}
            disabled={!canChange}
            onCheckedChange={(on) => set({ on })}
          />
        }
        footer={
          dirty && canChange ? (
            <>
              <Button
                variant="ghost"
                disabled={busy}
                onClick={() => setValue(opened)}
              >
                Discard
              </Button>
              <Button disabled={busy} onClick={() => void save()}>
                {busy && <Spinner data-icon="inline-start" />}
                Save brief
              </Button>
            </>
          ) : undefined
        }
      >
        {value.on ? (
          <FieldGroup>
            <Field>
              <FieldLabel htmlFor="posting-brief">Posting brief</FieldLabel>
              <Textarea
                id="posting-brief"
                disabled={!canChange}
                value={value.brief}
                maxLength={2000}
                rows={4}
                placeholder="What we shipped this week, for agencies that build voice agents. Plain, specific, one idea a post."
                onChange={(e) => set({ brief: e.target.value })}
              />
              <FieldDescription>
                AI writes each post from this and the newest items in Knowledge,
                never the same item twice. Nothing is posted until the brief has
                words.
              </FieldDescription>
            </Field>
            <Field>
              <FieldLabel>Days</FieldLabel>
              <ToggleGroup
                type="multiple"
                variant="outline"
                aria-label="Days to post"
                disabled={!canChange}
                value={value.days.map(String)}
                onValueChange={(v) => v.length && set({ days: v.map(Number) })}
              >
                {DAYS.map((d) => (
                  <ToggleGroupItem
                    key={d.value}
                    value={String(d.value)}
                    aria-label={d.long}
                    className="px-2.5"
                  >
                    {d.short}
                  </ToggleGroupItem>
                ))}
              </ToggleGroup>
            </Field>
            <Field>
              <FieldLabel>Times</FieldLabel>
              <FieldDescription>
                In the business time zone this install keeps.
              </FieldDescription>
              <ol className="flex flex-wrap gap-2">
                {times.map((t, i) => (
                  <li key={i} className="flex items-center gap-1">
                    <Input
                      type="time"
                      aria-label={`Time ${i + 1}`}
                      value={t}
                      onChange={(e) =>
                        set({
                          times: times.map((x, j) =>
                            j === i ? e.target.value : x,
                          ),
                        })
                      }
                      className="w-32"
                      disabled={!canChange}
                    />
                    <Button
                      variant="ghost"
                      size="icon"
                      aria-label={`Remove time ${i + 1}`}
                      disabled={!canChange || times.length === 1}
                      onClick={() =>
                        set({ times: times.filter((_, j) => j !== i) })
                      }
                    >
                      <Trash2 />
                    </Button>
                  </li>
                ))}
              </ol>
              <div>
                <Button
                  variant="outline"
                  size="sm"
                  disabled={!canChange || times.length >= MAX_TIMES}
                  onClick={() => set({ times: [...times, "12:00"] })}
                >
                  <Plus data-icon="inline-start" />
                  Add a time
                </Button>
              </div>
            </Field>
            <Field>
              <FieldLabel htmlFor="posting-max">Most posts a day</FieldLabel>
              <Input
                id="posting-max"
                type="number"
                min={1}
                max={10}
                value={value.maxPerDay}
                onChange={(e) =>
                  set({ maxPerDay: Number(e.target.value) || 1 })
                }
                className="w-20"
                disabled={!canChange}
              />
            </Field>
            <Field orientation="horizontal">
              <FieldContent>
                <FieldLabel htmlFor="posting-links">Links in posts</FieldLabel>
                <FieldDescription>
                  Off: no link in any post, whatever the brief says. X reaches
                  fewer people with a link in the post.
                </FieldDescription>
              </FieldContent>
              <Switch
                id="posting-links"
                checked={value.links}
                onCheckedChange={(links) => set({ links })}
                disabled={!canChange}
              />
            </Field>
          </FieldGroup>
        ) : (
          <p className="text-[13px] text-muted-foreground">
            Off: AI posts nothing on {handle}. Replies to people still wait in
            the Inbox.
          </p>
        )}
      </Card>
    </div>
  );
}

/** A titled card, with its switch at the top and its Save at the bottom. */
function Card({
  title,
  hint,
  action,
  footer,
  children,
}: {
  title: string;
  hint: string;
  action: ReactNode;
  footer?: ReactNode;
  children: ReactNode;
}) {
  return (
    <section
      aria-label={title}
      className="rounded-xl bg-white ring-1 ring-border"
    >
      <div className="flex flex-wrap items-start justify-between gap-x-3 gap-y-1.5 px-4 pt-3 pb-1">
        <div className="flex min-w-36 flex-1 flex-col gap-0.5">
          <h3 className="text-[14px] font-semibold tracking-[-0.01em]">
            {title}
          </h3>
          {hint && (
            <span className="text-[12px] text-muted-foreground">{hint}</span>
          )}
        </div>
        {action}
      </div>
      <div className="divide-y divide-border [&>*]:px-4 [&>*]:py-3">
        {children}
      </div>
      {footer ? (
        <div className="flex items-center justify-end gap-2 border-t px-4 py-3">
          {footer}
        </div>
      ) : null}
    </section>
  );
}
