/**
 * Gmail's whole page: Overview, the mail of each day; Tools, what an agent
 * can do through a mailbox its owner lets agents use; and Settings, each
 * mailbox and what its owner allows. Each person signs in to their own.
 */
import {
  PageFrame,
  SignInApp,
  ToolList,
  usePageTab,
  useHostActions,
  type ProvidedTool,
} from "@shipvoice/sdk-ui";
import {
  Alert,
  AlertDescription,
  Button,
  Empty,
  EmptyDescription,
  EmptyHeader,
  EmptyTitle,
  Skeleton,
  Spinner,
} from "@shipvoice/sdk-ui/kit";
import { LayoutDashboard, Settings2, Wrench } from "lucide-react";
import { useEffect, useState } from "react";

import { useConnect } from "./connect.js";
import { OverviewPanel } from "./overview.js";
import { Returned } from "./returned.js";
import { SettingsPanel } from "./settings.js";

/** A signed-out person is told by the host itself, so the page says nothing. */
const signedOut = (e: unknown): boolean =>
  e instanceof Error && "status" in e && e.status === 401;

export function Gmail() {
  const api = useHostActions().teamMailboxes;
  const signIn = api?.returned;
  // Back from Google's sign-in, the new mailbox is what the person looks for.
  const [tab, setTab] = usePageTab(
    signIn
      ? ["settings", "overview", "tools"]
      : ["overview", "tools", "settings"],
  );
  const [offered, setOffered] = useState<ProvidedTool[] | null>(null);
  const { busy, problem: refused, connect } = useConnect();
  const [problem, setProblem] = useState<string | null>(null);
  // Whether the Google app is set up; null while unknown.
  const [appReady, setAppReady] = useState<boolean | null>(null);

  useEffect(() => {
    let live = true;
    (api?.tools?.() ?? Promise.resolve([]))
      .then((list) => live && setOffered(list))
      .catch((e: unknown) => {
        if (live && !signedOut(e)) setProblem("The tools could not be read.");
      });
    return () => {
      live = false;
    };
  }, [api]);

  // Until the app is set up it comes first; after, the mailboxes do.
  const app = <SignInApp key="app" app="google" onReady={setAppReady} card />;
  const mailboxes = <SettingsPanel key="mailboxes" />;

  return (
    <PageFrame
      name="Gmail"
      actions={
        <Button
          disabled={busy || appReady === false}
          onClick={async () => {
            // What is missing is set up, and said, on Settings.
            if (!(await connect())) setTab("settings");
          }}
        >
          {busy && <Spinner data-icon="inline-start" />}
          Connect a Gmail
        </Button>
      }
      tabs={[
        { id: "overview", label: "Overview", icon: LayoutDashboard },
        {
          id: "tools",
          label: "Tools",
          icon: Wrench,
          count: offered?.length ?? null,
        },
        { id: "settings", label: "Settings", icon: Settings2 },
      ]}
      tab={tab}
      onTab={(id) => setTab(id)}
    >
      <Returned />
      {problem && tab === "tools" && (
        <Alert variant="destructive">
          <AlertDescription>{problem}</AlertDescription>
        </Alert>
      )}

      {!api ? (
        <Empty className="border border-dashed">
          <EmptyHeader>
            <EmptyTitle>Mailboxes live in ShipVoice</EmptyTitle>
            <EmptyDescription>
              Each person connects their own Gmail in ShipVoice Pro, and their
              mailboxes show here.
            </EmptyDescription>
          </EmptyHeader>
        </Empty>
      ) : tab === "overview" ? (
        <OverviewPanel />
      ) : tab === "settings" ? (
        <>
          {refused && (
            <Alert variant="destructive">
              <AlertDescription>{refused}</AlertDescription>
            </Alert>
          )}
          {appReady === false ? [app, mailboxes] : [mailboxes, app]}
        </>
      ) : offered === null ? (
        !problem && (
          <div
            aria-busy="true"
            aria-label="Loading tools"
            className="flex flex-col gap-2"
          >
            <Skeleton className="h-10 w-full rounded-[10px]" />
            <Skeleton className="h-10 w-full rounded-[10px]" />
          </div>
        )
      ) : (
        <ToolList tools={offered} />
      )}
    </PageFrame>
  );
}
