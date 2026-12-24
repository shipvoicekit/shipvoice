/**
 * Google Calendar's page: Tools, Team and Account. The Google app is entered
 * once and every Google integration reuses it; each person on the team then
 * signs in with their own calendar. Setting it up makes Google the project's
 * one calendar provider, which the host's Calendar reads.
 */
import {
  PageFrame,
  SignInApp,
  ToolList,
  usePageTab,
  useHostActions,
  useToast,
} from "@shipvoice/sdk-ui";
import {
  Avatar,
  AvatarFallback,
  Button,
  Chip,
  Item,
  ItemActions,
  ItemContent,
  ItemDescription,
  ItemGroup,
  ItemMedia,
  ItemTitle,
  Skeleton,
} from "@shipvoice/sdk-ui/kit";
import { Copy, KeyRound, UserPlus, Users, Wrench } from "lucide-react";
import { useEffect, useState } from "react";

import type { TeamCalendars } from "./host.js";
import { GOOGLE_CALENDAR_TOOLS } from "./tools.js";

function initials(name: string): string {
  const parts = name.trim().split(/\s+/);
  return (
    (parts[0]?.[0] ?? "") + (parts.length > 1 ? (parts.at(-1)?.[0] ?? "") : "")
  ).toUpperCase();
}

export function GoogleCalendar() {
  const api = useHostActions().teamCalendars;
  const toast = useToast();
  // undefined while reading; null where team calendars are not built here.
  const [team, setTeam] = useState<TeamCalendars | null | undefined>(undefined);
  // Whether the Google app is set up; null while reading.
  const [appReady, setAppReady] = useState<boolean | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [tab, setTab] = usePageTab(["tools", "team", "account"]);

  useEffect(() => {
    let live = true;
    (api?.read() ?? Promise.resolve(null))
      .then((t) => live && setTeam(t))
      .catch(() => live && setTeam(null));
    api
      ?.appReady()
      .then((ready) => live && setAppReady(ready))
      .catch(() => undefined);
    return () => {
      live = false;
    };
  }, [api]);

  const on = team?.provider === "google";
  const people = on ? team.people : [];
  const connected = people.filter((p) => p.connection).length;
  const working = on && appReady === true && connected > 0;

  async function chooseGoogle(): Promise<void> {
    if (!api) return;
    setBusy("provider");
    try {
      await api.useGoogle();
      setTeam(await api.read());
      setTab("team");
    } catch (e: unknown) {
      toast.error(
        e instanceof Error ? e.message : "That did not work. Try again.",
      );
    } finally {
      setBusy(null);
    }
  }

  async function connect(id: string): Promise<void> {
    if (!api) return;
    setBusy(id);
    try {
      const out = await api.connect(id);
      if (out.url) window.location.assign(out.url);
      else if (out.person) {
        const now = out.person;
        setTeam((t) =>
          t
            ? { ...t, people: t.people.map((p) => (p.id === id ? now : p)) }
            : t,
        );
        toast.success(`${now.name}'s Google Calendar is connected`);
      }
    } catch (e: unknown) {
      toast.error(
        e instanceof Error ? e.message : "That did not work. Try again.",
      );
    } finally {
      setBusy(null);
    }
  }

  async function copyLink(id: string, name: string): Promise<void> {
    if (!api) return;
    try {
      await navigator.clipboard.writeText(await api.signInLink(id));
      toast.success(`Copied. Send it to ${name}.`);
    } catch {
      toast.error("The link could not be copied. Try again.");
    }
  }

  // Connect walks the steps in order: the app, then Google as the calendar.
  function start(): void {
    if (appReady !== true) setTab("account");
    else if (on) setTab("team");
    else void chooseGoogle();
  }

  return (
    <PageFrame
      name="Google Calendar"
      status={
        <Chip variant="caption" color={working ? "success" : "soft"}>
          {working ? "Connected" : "Not connected"}
        </Chip>
      }
      actions={
        working ? (
          <Button variant="outline" onClick={() => setTab("account")}>
            Manage
          </Button>
        ) : (
          <Button
            disabled={busy !== null || team === undefined}
            onClick={start}
          >
            Connect
          </Button>
        )
      }
      tabs={[
        {
          id: "tools",
          label: "Tools",
          icon: Wrench,
          count: GOOGLE_CALENDAR_TOOLS.length,
        },
        {
          id: "team",
          label: "Team",
          icon: Users,
          count: on ? people.length : null,
        },
        { id: "account", label: "Account", icon: KeyRound },
      ]}
      tab={tab}
      onTab={(id) => setTab(id)}
      bodyClassName="block max-w-[1100px]"
    >
      {tab === "tools" && <ToolList tools={GOOGLE_CALENDAR_TOOLS} />}
      {tab === "account" && <SignInApp app="google" onReady={setAppReady} />}
      {tab === "team" &&
        (team === undefined ? (
          <Skeleton className="h-40 w-full rounded-[22px]" />
        ) : team === null ? (
          <p className="text-[14px] text-muted-foreground">
            Open a client to set up its team calendars.
          </p>
        ) : !on ? (
          <div className="flex flex-col items-start gap-3">
            <p className="text-[14px] text-muted-foreground">
              Make Google Calendar this project's calendar, then each person
              connects theirs.
            </p>
            <Button
              disabled={busy !== null || appReady !== true}
              onClick={start}
            >
              Use Google Calendar
            </Button>
          </div>
        ) : (
          <div className="flex flex-col gap-2">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <p className="text-[13px] text-muted-foreground tabular-nums">
                {people.length === 0
                  ? "No one is on this client's team yet. Add the people whose calendars agents book."
                  : `${connected} of ${people.length} connected`}
              </p>
              {/* People live in Settings, Team. Focus comes back here when the
                    sheet closes, so the list is read again then. */}
              <Button
                variant={people.length === 0 ? "default" : "ghost"}
                size="sm"
                onClick={() => api?.addPeople()}
                onFocus={() => void api?.read().then(setTeam, () => undefined)}
              >
                <UserPlus data-icon="inline-start" />
                Add people
              </Button>
            </div>
            {people.length > 0 && (
              <ItemGroup className="rounded-[22px] ring-1 ring-black/[.06]">
                {people.map((p) => (
                  <Item key={p.id} size="sm">
                    <ItemMedia>
                      <Avatar className="size-7">
                        <AvatarFallback
                          className="text-[11px] font-semibold text-white"
                          style={{ backgroundColor: p.color }}
                        >
                          {initials(p.name)}
                        </AvatarFallback>
                      </Avatar>
                    </ItemMedia>
                    <ItemContent>
                      <ItemTitle>{p.name}</ItemTitle>
                      <ItemDescription>
                        {p.connection
                          ? `Connected as ${p.connection.account}`
                          : "Not connected"}
                      </ItemDescription>
                    </ItemContent>
                    {!p.connection && (
                      <ItemActions>
                        <Button
                          variant="ghost"
                          size="sm"
                          aria-label={`Copy a sign-in link for ${p.name}`}
                          onClick={() => void copyLink(p.id, p.name)}
                        >
                          <Copy data-icon="inline-start" />
                          Copy sign-in link
                        </Button>
                        <Button
                          variant="outline"
                          size="sm"
                          disabled={busy !== null || appReady !== true}
                          aria-label={`Connect ${p.name}'s Google Calendar`}
                          onClick={() => void connect(p.id)}
                        >
                          Connect
                        </Button>
                      </ItemActions>
                    )}
                  </Item>
                ))}
              </ItemGroup>
            )}
          </div>
        ))}
    </PageFrame>
  );
}
