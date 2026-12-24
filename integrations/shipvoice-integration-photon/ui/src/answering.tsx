/**
 * Who answers a client's Photon lines (the founder, 2026-12-05).
 *
 * Every message that comes to the client's Photon project, on iMessage, SMS,
 * WhatsApp, Telegram or email, is answered by one agent of the client, the
 * way a phone number points at one agent. With none picked, messages wait in
 * the Inbox for the team. When Photon cannot post here (no public address,
 * or it refused the webhook), the panel says why instead.
 */
import { MessagesSquare } from "lucide-react";
import { useEffect, useState } from "react";

import { useCanChange, useHostActions } from "@shipvoice/sdk-ui";
import {
  Alert,
  AlertDescription,
  AlertTitle,
  IconTile,
  Select,
  SelectContent,
  SelectGroup,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@shipvoice/sdk-ui/kit";

import type { PhotonSettings } from "./host.js";

const PANEL = "rounded-[22px] bg-background p-5 ring-1 ring-black/[.06]";
const NOBODY = "nobody";
const CHANNEL: Record<string, string> = {
  imessage: "iMessage",
  sms: "SMS",
  whatsapp: "WhatsApp",
  whatsapp_business: "WhatsApp",
  telegram: "Telegram",
  email: "Email",
};

function listed(names: string[]): string {
  if (names.length < 2) return names[0] ?? "";
  return `${names.slice(0, -1).join(", ")} and ${names[names.length - 1]}`;
}

export function WhoAnswers() {
  const { photon } = useHostActions();
  const canChange = useCanChange();
  const [settings, setSettings] = useState<PhotonSettings | null>(null);
  const [agents, setAgents] = useState<{ id: string; name: string }[]>([]);
  const [note, setNote] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (!photon) return;
    let live = true;
    void Promise.all([photon.read(), photon.agents()])
      .then(([found, listed]) => {
        if (!live) return;
        setSettings(found);
        setAgents(listed);
      })
      .catch(
        () =>
          live &&
          setNote("Who answers could not be read. Try again in a moment."),
      );
    return () => {
      live = false;
    };
  }, [photon]);

  if (!photon || !settings) {
    return note ? (
      <p role="status" className="text-[13px] text-muted-foreground">
        {note}
      </p>
    ) : null;
  }

  const { setAgent } = photon;
  async function pick(value: string): Promise<void> {
    setBusy(true);
    setNote(null);
    try {
      setSettings(await setAgent(value === NOBODY ? null : value));
    } catch {
      setNote("The agent was not saved. Try again in a moment.");
    } finally {
      setBusy(false);
    }
  }

  const heard = settings.channels.map((c) => CHANNEL[c] ?? c);

  return (
    <section
      aria-label="Who answers"
      className={`${PANEL} flex max-w-2xl flex-col gap-4`}
    >
      <div className="flex items-start gap-3">
        <IconTile
          variant="soft"
          size="sm"
          className="flex-none text-muted-foreground"
        >
          <MessagesSquare aria-hidden="true" />
        </IconTile>
        <div className="flex min-w-0 flex-col gap-1">
          <h3 className="text-[15px] font-semibold">Who answers</h3>
          <p className="text-[13px] text-muted-foreground">
            One agent answers every message to this client&apos;s Photon lines.
            With none picked, messages wait in the Inbox for the team.
          </p>
        </div>
      </div>
      {settings.state === "refused" && settings.problem ? (
        <Alert variant="destructive">
          <AlertTitle>Photon cannot send messages here</AlertTitle>
          <AlertDescription>{settings.problem}</AlertDescription>
        </Alert>
      ) : (
        <Select
          value={settings.agent_id ?? NOBODY}
          onValueChange={(v) => void pick(v)}
          disabled={!canChange || busy}
        >
          <SelectTrigger aria-label="Agent that answers" className="w-72">
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            <SelectGroup>
              <SelectItem value={NOBODY}>
                Nobody, the team answers in the Inbox
              </SelectItem>
              {agents.map((a) => (
                <SelectItem key={a.id} value={a.id}>
                  {a.name}
                </SelectItem>
              ))}
            </SelectGroup>
          </SelectContent>
        </Select>
      )}
      <p className="text-[13px] text-muted-foreground">
        {heard.length
          ? `Messages have come in on ${listed(heard)}, so the agent can write first there.`
          : "No message has come in yet. Until one does, the agent can only answer."}
      </p>
      {note && (
        <p role="status" className="text-[13px] text-muted-foreground">
          {note}
        </p>
      )}
    </section>
  );
}
