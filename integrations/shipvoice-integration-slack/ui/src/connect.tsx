/**
 * Connects Slack. There is no Slack app of ours: the agency makes its own from
 * the manifest below (it only posts and lists channels), installs it in its
 * workspace and pastes the bot token; or it pastes one incoming webhook URL,
 * which posts to one channel and lists none.
 */
import { useProject, useToast, type ConnectProps } from "@shipvoice/sdk-ui";
import { ConnectFrame, useConnectChannel } from "@shipvoice/sdk-ui/alerts";
import {
  Button,
  DialogFooter,
  Input,
  Step,
  ToggleGroup,
  ToggleGroupItem,
} from "@shipvoice/sdk-ui/kit";
import { Check, Copy, ExternalLink } from "lucide-react";
import { useState } from "react";

export const SLACK_SCOPES = [
  "chat:write",
  "chat:write.public",
  "channels:read",
];

/** The app the agency makes in its own workspace: a bot that posts and lists channels. */
function manifest(brand: string): string {
  const name = `${brand} alerts`.slice(0, 35);
  return JSON.stringify(
    {
      display_information: {
        name,
        description: "Voice agent alerts from your console.",
      },
      features: { bot_user: { display_name: name, always_online: false } },
      oauth_config: { scopes: { bot: SLACK_SCOPES } },
      settings: { org_deploy_enabled: false, socket_mode_enabled: false },
    },
    null,
    2,
  );
}

function Manifest({ brand }: { brand: string }) {
  const [copied, setCopied] = useState(false);
  const toast = useToast();
  const text = manifest(brand);
  return (
    <div className="relative min-w-0">
      <pre
        aria-label="App manifest"
        className="max-h-44 overflow-auto rounded-[12px] bg-band p-3 pr-12 font-mono text-[12px] leading-[18px]"
      >
        {text}
      </pre>
      <Button
        type="button"
        variant="ghost"
        size="icon"
        aria-label={copied ? "Copied" : "Copy manifest"}
        className="absolute top-1 right-1"
        onClick={() =>
          void navigator.clipboard
            ?.writeText(text)
            .then(() => setCopied(true))
            .catch(() =>
              toast.error("Could not copy. Select the text instead."),
            )
        }
      >
        {copied ? <Check /> : <Copy />}
      </Button>
    </div>
  );
}

export function ConnectSlack({ onConnected, ...dialog }: ConnectProps) {
  const project = useProject().name;
  const [method, setMethod] = useState<"bot_token" | "webhook">("bot_token");
  const [value, setValue] = useState("");
  const toast = useToast();
  const { connect, busy, problem, setProblem } = useConnectChannel("slack", {
    unreachable: "Slack did not answer. Try again.",
    onDone: (workspace) => {
      setValue("");
      toast.success(`Slack connected to ${workspace}`);
      onConnected();
    },
  });

  function close(open: boolean): void {
    if (!open) {
      setValue("");
      setProblem(null);
    }
    dialog.onOpenChange(open);
  }

  function submit(): void {
    const v = value.trim();
    if (method === "bot_token" && !v.startsWith("xoxb-")) {
      setProblem(
        "A bot token starts with xoxb-. Copy it from OAuth & Permissions in your app.",
      );
    } else if (
      method === "webhook" &&
      !v.startsWith("https://hooks.slack.com/")
    ) {
      setProblem("A Slack webhook URL starts with https://hooks.slack.com/.");
    } else {
      void connect(
        method === "bot_token" ? { method, token: v } : { method, url: v },
      );
    }
  }

  return (
    <ConnectFrame
      {...dialog}
      onOpenChange={close}
      title="Slack"
      posts="to its channels"
    >
      <form
        className="flex min-w-0 flex-col gap-6"
        onSubmit={(e) => {
          e.preventDefault();
          submit();
        }}
      >
        <ToggleGroup
          type="single"
          variant="outline"
          spacing={0}
          aria-label="How to connect"
          value={method}
          onValueChange={(v) => {
            if (!v) return;
            setMethod(v as "bot_token" | "webhook");
            setValue("");
            setProblem(null);
          }}
          className="w-full"
        >
          <ToggleGroupItem value="bot_token" className="h-9 flex-1 text-[14px]">
            Bot token
          </ToggleGroupItem>
          <ToggleGroupItem value="webhook" className="h-9 flex-1 text-[14px]">
            Incoming webhook
          </ToggleGroupItem>
        </ToggleGroup>

        {method === "bot_token" ? (
          <>
            <Step
              title="1. Make the app in your workspace"
              hint="It can post and list channels, nothing else. Slack does not review an app kept in its own workspace."
            >
              <Manifest brand={project} />
              <Button asChild variant="outline" className="w-fit">
                <a
                  href="https://api.slack.com/apps?new_app=1"
                  target="_blank"
                  rel="noreferrer"
                >
                  Open Slack apps, From a manifest
                  <ExternalLink aria-hidden="true" />
                </a>
              </Button>
            </Step>
            <Step
              title="2. Install it and paste the bot token"
              hint="Install to Workspace, then copy the Bot User OAuth Token under OAuth & Permissions."
            >
              <Input
                aria-label="Bot token"
                type="password"
                autoComplete="off"
                placeholder="xoxb-..."
                value={value}
                onChange={(e) => setValue(e.target.value)}
                className="h-9 text-[14px]"
              />
            </Step>
          </>
        ) : (
          <Step
            title="Paste an incoming webhook URL"
            hint="Posts to one channel only, with no channel list. Add Incoming Webhooks to an app in Slack and pick the channel there."
          >
            <Input
              aria-label="Webhook URL"
              type="password"
              autoComplete="off"
              placeholder="https://hooks.slack.com/services/..."
              value={value}
              onChange={(e) => setValue(e.target.value)}
              className="h-9 text-[14px]"
            />
          </Step>
        )}
        {problem && (
          <p role="alert" className="text-[13px] text-destructive">
            {problem}
          </p>
        )}
        <DialogFooter>
          <Button type="button" variant="outline" onClick={() => close(false)}>
            Cancel
          </Button>
          <Button type="submit" disabled={!value.trim() || busy}>
            {busy ? "Connecting…" : "Connect"}
          </Button>
        </DialogFooter>
      </form>
    </ConnectFrame>
  );
}
