import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { WithHost, fakeHost } from "@shipvoice/sdk-ui/testing";
import gmail, { MailboxesPanel, type Mailbox } from "../src";

const mine: Mailbox = {
  id: "mb_1",
  address: "dana@agency.test",
  owner_id: "u1",
  mine: true,
  status: "connected",
  problem: null,
  last_read_at: null,
  can_send: true,
  private: false,
  agents: false,
};
const theirs: Mailbox = {
  id: "mb_2",
  address: "sam@agency.test",
  owner_id: "u2",
  mine: false,
  owner_name: "Sam",
  can_remove: true,
  status: "connected",
  problem: null,
  last_read_at: null,
  private: true,
};

function shown(responses: Record<string, unknown>) {
  const host = fakeHost({ connection: null, responses });
  render(
    <WithHost host={host}>
      <MailboxesPanel />
    </WithHost>,
  );
  return host;
}

test("Gmail's page is one Mailboxes tab", () => {
  expect(gmail.id).toBe("gmail");
  expect(gmail.tabs?.map((t) => t.label)).toEqual(["Mailboxes"]);
});

test("each person's mailboxes are listed from Pro's own routes", async () => {
  const host = shown({ "GET console:/projects/proj_1/gmail": [mine, theirs] });
  expect(await screen.findByText("dana@agency.test")).toBeTruthy();
  expect(screen.getByText("You")).toBeTruthy();
  expect(screen.getByText("Private")).toBeTruthy();
  expect(screen.getByText(/Sam\. Not read yet/)).toBeTruthy();
  expect(host.calls[0]).toEqual({
    method: "GET",
    path: "/projects/proj_1/gmail",
    on: "console",
  });
});

test("the owner keeps their mail private with one switch", async () => {
  const host = shown({
    "GET console:/projects/proj_1/gmail": [mine],
    "PUT console:/projects/proj_1/gmail/mb_1/private": null,
  });
  fireEvent.click(
    await screen.findByRole("switch", { name: "Keep my mail private" }),
  );
  await waitFor(() =>
    expect(host.calls).toContainEqual({
      method: "PUT",
      path: "/projects/proj_1/gmail/mb_1/private",
      body: { on: true },
      on: "console",
    }),
  );
  expect(
    screen
      .getByRole("switch", { name: "Keep my mail private" })
      .getAttribute("aria-checked"),
  ).toBe("true");
});

test("no mailbox yet says how mail reaches contacts", async () => {
  shown({ "GET console:/projects/proj_1/gmail": [] });
  expect(await screen.findByText("No mailbox is connected yet")).toBeTruthy();
});

test("a list that cannot be read says so", async () => {
  shown({});
  expect(
    await screen.findByText("The mailboxes could not be read."),
  ).toBeTruthy();
});
