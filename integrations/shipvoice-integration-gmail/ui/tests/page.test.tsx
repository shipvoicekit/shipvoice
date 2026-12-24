import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import type { HostActions, SignInAppProps } from "@shipvoice/sdk-ui";
import { WithHost, fakeHost } from "@shipvoice/sdk-ui/testing";
import { useEffect } from "react";
import { vi } from "vitest";

import gmail, { Gmail } from "../src";

const mailboxes = {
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

test("Gmail draws its whole page, on Tools first", async () => {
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
  await screen.findByText("send_email");
});

test("a sign-in that came back is said on Mailboxes", async () => {
  page({ returned: { result: "declined" } });
  await screen.findByText(
    "Google sign-in was cancelled. Nothing was connected.",
  );
  expect(
    screen.getByRole("tab", { name: "Mailboxes" }).ariaSelected ??
      screen
        .getByRole("tab", { name: "Mailboxes" })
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
