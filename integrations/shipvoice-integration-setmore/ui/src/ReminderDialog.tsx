/** One reminder's settings: how it goes out, when, from whom, and its words. */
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
  Segments,
  Select,
  SelectContent,
  SelectGroup,
  SelectItem,
  SelectTrigger,
  SelectValue,
  Switch,
  Textarea,
  ToggleGroupItem,
} from "@shipvoice/sdk-ui/kit";
import { useState } from "react";

import type {
  Reminder,
  ReminderChannel,
  RemindersSettings,
  RemindersState,
} from "./host.js";
import { BEFORE, CHANNELS, wordsFor } from "./words.js";

const VOICEMAIL =
  "Hi {first_name}, this is {business_name}, calling about your appointment on {appointment_date} at {appointment_time}.";

export function ReminderDialog({
  reminder,
  state,
  isNew,
  saving,
  onSave,
  onRemove,
  onClose,
}: {
  reminder: Reminder;
  state: RemindersState;
  isNew: boolean;
  saving: boolean;
  onSave: (next: Reminder, who: Partial<RemindersSettings>) => Promise<void>;
  onRemove: () => Promise<void>;
  onClose: () => void;
}) {
  const [draft, setDraft] = useState(reminder);
  const [agent, setAgent] = useState(state.agent_id ?? "");
  const [mailbox, setMailbox] = useState(state.mailbox_id ?? "");
  const change = (next: Partial<Reminder>) =>
    setDraft((d) => ({ ...d, ...next }));

  const isEmail = draft.channel === "email";
  const isCall = draft.channel === "call";
  const complete =
    isCall ||
    (draft.body.trim() !== "" && (!isEmail || draft.subject.trim() !== ""));

  return (
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      <DialogContent className="sm:max-w-md">
        <DialogHeader>
          <DialogTitle>{isNew ? "Add a reminder" : "Reminder"}</DialogTitle>
          <DialogDescription className="sr-only">
            How it goes out, and when.
          </DialogDescription>
        </DialogHeader>
        <form
          className="flex flex-col gap-5"
          onSubmit={(e) => {
            e.preventDefault();
            void onSave(
              draft,
              isEmail
                ? { mailbox_id: mailbox || null }
                : { agent_id: agent || null },
            );
          }}
        >
          <FieldGroup>
            <Segments
              type="single"
              aria-label="How"
              value={draft.channel}
              onValueChange={(channel: string) =>
                channel &&
                change({
                  channel: channel as ReminderChannel,
                  ...wordsFor(channel as ReminderChannel),
                })
              }
            >
              {(Object.keys(CHANNELS) as ReminderChannel[]).map((c) => (
                <ToggleGroupItem key={c} value={c}>
                  {CHANNELS[c]}
                </ToggleGroupItem>
              ))}
            </Segments>

            <Field>
              <FieldLabel htmlFor="reminder-when">When</FieldLabel>
              <Select
                value={String(draft.before)}
                onValueChange={(v) => change({ before: Number(v) })}
              >
                <SelectTrigger id="reminder-when">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  <SelectGroup>
                    {BEFORE.map((b) => (
                      <SelectItem key={b.minutes} value={String(b.minutes)}>
                        {b.label}
                      </SelectItem>
                    ))}
                  </SelectGroup>
                </SelectContent>
              </Select>
            </Field>

            {isEmail ? (
              <Field>
                <FieldLabel htmlFor="reminder-from">From</FieldLabel>
                {state.mailboxes.length === 0 ? (
                  <FieldDescription>
                    Connect a mailbox under Gmail first.
                  </FieldDescription>
                ) : (
                  <Select value={mailbox} onValueChange={setMailbox}>
                    <SelectTrigger id="reminder-from">
                      <SelectValue placeholder="Choose a mailbox" />
                    </SelectTrigger>
                    <SelectContent>
                      <SelectGroup>
                        {state.mailboxes.map((m) => (
                          <SelectItem key={m.id} value={m.id}>
                            {m.address}
                          </SelectItem>
                        ))}
                      </SelectGroup>
                    </SelectContent>
                  </Select>
                )}
              </Field>
            ) : (
              <Field>
                <FieldLabel htmlFor="reminder-agent">Agent</FieldLabel>
                <Select value={agent} onValueChange={setAgent}>
                  <SelectTrigger id="reminder-agent">
                    <SelectValue placeholder="Choose an agent" />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectGroup>
                      {state.agents.map((a) => (
                        <SelectItem key={a.id} value={a.id}>
                          {a.name}
                        </SelectItem>
                      ))}
                    </SelectGroup>
                  </SelectContent>
                </Select>
                <FieldDescription>
                  Every call and text goes out from this agent.
                </FieldDescription>
              </Field>
            )}

            {isEmail && (
              <Field>
                <FieldLabel htmlFor="reminder-subject">Subject</FieldLabel>
                <Input
                  id="reminder-subject"
                  value={draft.subject}
                  onChange={(e) => change({ subject: e.target.value })}
                />
              </Field>
            )}

            {isCall && (
              <Field orientation="horizontal">
                <FieldLabel htmlFor="reminder-voicemail">
                  Leave a voicemail
                </FieldLabel>
                <Switch
                  id="reminder-voicemail"
                  checked={draft.body !== ""}
                  onCheckedChange={(on) =>
                    change({ body: on ? VOICEMAIL : "" })
                  }
                />
              </Field>
            )}

            {(!isCall || draft.body !== "") && (
              <Field>
                <FieldLabel htmlFor="reminder-words">
                  {isCall ? "Voicemail" : "Message"}
                </FieldLabel>
                <Textarea
                  id="reminder-words"
                  rows={4}
                  value={draft.body}
                  onChange={(e) => change({ body: e.target.value })}
                />
              </Field>
            )}
          </FieldGroup>
          <DialogFooter className="mt-0">
            {!isNew && (
              <Button
                type="button"
                variant="ghost"
                className="sm:mr-auto"
                disabled={saving}
                onClick={() => void onRemove()}
              >
                Remove
              </Button>
            )}
            <Button type="submit" disabled={saving || !complete}>
              Save
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
