/**
 * Connects Microsoft Teams with one channel's workflow webhook. There is no
 * Teams app of ours: the team adds Teams' own workflow and pastes its URL.
 */
import { useToast, type ConnectProps } from "@shipvoice/sdk-ui";
import { ConnectFrame, useConnectChannel } from "@shipvoice/sdk-ui/alerts";
import { Button, DialogFooter, Input, Step } from "@shipvoice/sdk-ui/kit";
import { useState } from "react";

export function ConnectTeams({ onConnected, ...dialog }: ConnectProps) {
  const [url, setUrl] = useState("");
  const [name, setName] = useState("");
  const toast = useToast();
  const { connect, busy, problem, setProblem } = useConnectChannel("teams", {
    unreachable: "Teams could not be reached. Try again.",
    onDone: (channel) => {
      setUrl("");
      toast.success(`Teams connected. Alerts can post to ${channel}.`);
      onConnected();
    },
  });
  return (
    <ConnectFrame
      {...dialog}
      title="Microsoft Teams"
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
          void connect({ url: url.trim(), name: name.trim() });
        }}
      >
        <Step title="Add the webhook workflow">
          <p className="text-[13px] text-muted-foreground">
            In Teams: the channel's menu, Workflows, then Post to a channel when
            a webhook request is received. Copy the URL it gives.
          </p>
        </Step>
        <Step title="Paste its URL and name the channel">
          <Input
            aria-label="Webhook URL"
            type="password"
            autoComplete="off"
            spellCheck={false}
            placeholder="https://....logic.azure.com/workflows/..."
            value={url}
            onChange={(e) => setUrl(e.target.value)}
          />
          <Input
            aria-label="Channel name"
            placeholder="Ops alerts"
            value={name}
            onChange={(e) => setName(e.target.value)}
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
