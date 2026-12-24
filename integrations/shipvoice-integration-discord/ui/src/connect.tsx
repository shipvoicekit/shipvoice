/**
 * Connects Discord with one channel's webhook URL. There is no Discord app of
 * ours; the host asks Discord for the webhook before keeping it.
 */
import { useToast, type ConnectProps } from "@shipvoice/sdk-ui";
import { ConnectFrame, useConnectChannel } from "@shipvoice/sdk-ui/alerts";
import { Button, DialogFooter, Input, Step } from "@shipvoice/sdk-ui/kit";
import { useState } from "react";

export function ConnectDiscord({ onConnected, ...dialog }: ConnectProps) {
  const [url, setUrl] = useState("");
  const toast = useToast();
  const { connect, busy, problem, setProblem } = useConnectChannel("discord", {
    unreachable: "Discord could not be reached. Try again.",
    onDone: (channel) => {
      setUrl("");
      toast.success(`Discord connected. Alerts can post to ${channel}.`);
      onConnected();
    },
  });
  return (
    <ConnectFrame
      {...dialog}
      title="Discord"
      posts="to one channel"
      onOpenChange={(open) => {
        if (!open) {
          setUrl("");
          setProblem(null);
        }
        dialog.onOpenChange(open);
      }}
    >
      <form
        className="flex min-w-0 flex-col gap-6"
        onSubmit={(e) => {
          e.preventDefault();
          void connect({ url: url.trim() });
        }}
      >
        <Step title="Make a webhook">
          <p className="text-[13px] text-muted-foreground">
            In Discord: the channel's settings, Integrations, Webhooks, New
            Webhook. Copy its URL.
          </p>
        </Step>
        <Step title="Paste its URL">
          <Input
            aria-label="Webhook URL"
            type="password"
            autoComplete="off"
            spellCheck={false}
            placeholder="https://discord.com/api/webhooks/..."
            value={url}
            onChange={(e) => setUrl(e.target.value)}
          />
        </Step>
        {problem && (
          <p role="alert" className="text-[13px] text-destructive">
            {problem}
          </p>
        )}
        <DialogFooter>
          <Button type="submit" disabled={busy || !url.trim()}>
            {busy ? "Checking…" : "Connect"}
          </Button>
        </DialogFooter>
      </form>
    </ConnectFrame>
  );
}
