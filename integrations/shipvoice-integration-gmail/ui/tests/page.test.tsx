import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import type {
  HostActions,
  MailOverview,
  SignInAppProps,
} from "@shipvoice/sdk-ui";
import { WithHost, fakeHost } from "@shipvoice/sdk-ui/testing";
import { useEffect } from "react";
import { vi } from "vitest";

import gmail, { Gmail } from "../src";

const READ: MailOverview = {
  read_at: "2026-12-23T20:00:00Z",
  received: 12,
  sent: 5,
  days: [
    { day: "2026-12-22", received: 7, sent: 2 },
    { day: "2026-12-23", received: 5, sent: 3 },
  ],
  mailboxes: [
    {
      id: "mb_1",
      address: "dana@agency.test",
      owner_id: "u1",
      mine: true,
      status: "connected",
      problem: null,
      last_read_at: "2026-12-23T20:00:00Z",
      received: 12,
      sent: 5,
    },
    {
      id: "mb_2",
      address: "sam@agency.test",
      owner_id: "u2",
      owner_name: "Sam",
      mine: false,
      status: "error",
      problem: "Google signed this mailbox out.",
      last_read_at: null,
      received: null,
      sent: null,
    },
  ],
};

const mailboxes = {
  overview: () => Promise.resolve(READ),
  readNow: () => Promise.resolve(),
  list: () => Promise.resolve([]),
  remove: () => Promise.resolve(),
  setPrivate: () => Promise.resolve(),
  setAgentUse: () => Promise.resolve(),
  tools: () => Promise.resolve([]),
};

function page(
  actions: Partial<NonNullable<HostActions["teamMailboxes"]>> = {},
  appReady = true,
) {
  function App({ onReady }: SignInAppProps) {
    useEffect(() => onReady(appReady), [onReady]);
    return appReady ? null : <p>Set up the Google app</p>;
  }
  const host = fakeHost({
    connection: null,
    actions: { teamMailboxes: { ...mailboxes, ...actions } },
    SignInApp: App,
  });
  render(
    <WithHost host={host}>
      <Gmail />
    </WithHost>,
  );
}

const button = (name: string) =>
  screen.getByRole("button", { name }) as HTMLButtonElement;

test("Gmail draws its whole page, on Overview first", async () => {
  expect(gmail.Page).toBe(Gmail);
  page({
    tools: () =>
      Promise.resolve([
        {
          id: "send_email",
          name: "Send an email",
          does: "Send an email from a mailbox.",
          access: "write",
          runs: "agent",
          params: [],
          planned: false,
          billed: false,
          agents: [],
        },
      ]),
  });
  expect(screen.getAllByRole("tab").map((t) => t.textContent)).toEqual([
    "Overview",
    "Tools",
    "Settings",
  ]);
  await screen.findByRole("img", {
    name: "Emails received and sent per day, last 7 days",
  });
  fireEvent.mouseDown(screen.getByRole("tab", { name: "Tools" }));
  await screen.findByText("send_email");
});

test("a sign-in that came back is said on Settings", async () => {
  page({ returned: { result: "declined" } });
  await screen.findByText(
    "Google sign-in was cancelled. Nothing was connected.",
  );
  expect(
    screen.getByRole("tab", { name: "Settings" }).ariaSelected ??
      screen
        .getByRole("tab", { name: "Settings" })
        .getAttribute("aria-selected"),
  ).toBe("true");
});

test("nobody signs in before the Google app is set up", async () => {
  page({}, false);
  fireEvent.click(button("Connect a Gmail"));
  await screen.findByText("Set up the Google app");
  expect(button("Sign in with Google").disabled).toBe(true);
});

test("a sign-in that cannot start says why in the dialog", async () => {
  const connect = vi.fn(() => Promise.reject(new Error("Google is down.")));
  page({ connect });
  fireEvent.click(button("Connect a Gmail"));
  fireEvent.click(
    await screen.findByRole("button", { name: "Sign in with Google" }),
  );
  await screen.findByText("Google is down.");
  await waitFor(() =>
    expect(button("Sign in with Google").disabled).toBe(false),
  );
});

test("overview counts each mailbox, and says which is not read", async () => {
  page();
  await screen.findByText("sam@agency.test is not being read");
  expect(screen.getByText("Google signed this mailbox out.")).toBeTruthy();
  const rows = screen.getAllByRole("row").slice(1);
  expect(rows[0]!.textContent).toContain("dana@agency.testYou125");
  // A teammate who keeps their mail private keeps how much of it there is.
  expect(rows[1]!.textContent).toContain("PrivatePrivate");
});

test("reading now reads the mailboxes, then shows what came", async () => {
  const readNow = vi.fn(() => Promise.resolve());
  const overview = vi.fn(() => Promise.resolve(READ));
  page({ readNow, overview });
  fireEvent.click(await screen.findByRole("button", { name: "Read now" }));
  await waitFor(() => expect(overview).toHaveBeenCalledTimes(2));
  expect(readNow).toHaveBeenCalledOnce();
});

test("with no mailbox, overview says how mail reaches contacts", async () => {
  page({ overview: () => Promise.resolve({ ...READ, mailboxes: [] }) });
  await screen.findByText("No mailbox is connected yet");
});

test("outside ShipVoice the page says where mailboxes live", () => {
  render(
    <WithHost host={fakeHost({ connection: null })}>
      <Gmail />
    </WithHost>,
  );
  expect(screen.getByText("Mailboxes live in ShipVoice")).toBeTruthy();
});
