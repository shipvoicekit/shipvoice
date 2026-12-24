import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { WithHost, fakeHost } from "@shipvoice/sdk-ui/testing";
import { SettingsPanel } from "../src/settings.js";
import type { Mailbox } from "../src";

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

function shown(list: Promise<Mailbox[]>) {
  const changes: string[] = [];
  const host = fakeHost({
    connection: null,
    actions: {
      teamMailboxes: {
        list: () => list,
        overview: () => Promise.reject(new Error("unused")),
        readNow: () => Promise.resolve(),
        remove: (id) => (changes.push(`remove ${id}`), Promise.resolve()),
        setPrivate: (id, on) => (
          changes.push(`private ${id} ${on}`),
          Promise.resolve()
        ),
        setAgentUse: (id, on) => (
          changes.push(`agents ${id} ${on}`),
          Promise.resolve()
        ),
      },
    },
  });
  render(
    <WithHost host={host}>
      <SettingsPanel />
    </WithHost>,
  );
  return changes;
}

test("each person's mailboxes are listed from the host", async () => {
  shown(Promise.resolve([mine, theirs]));
  expect(await screen.findByText("dana@agency.test")).toBeTruthy();
  expect(screen.getByText("You")).toBeTruthy();
  expect(screen.getByText("Sam")).toBeTruthy();
  expect(screen.getByText("Private")).toBeTruthy();
  expect(screen.getAllByText("Not yet")).toHaveLength(2);
  // Only the owner decides who sees a mailbox and whether agents use it.
  expect(screen.getAllByRole("switch")).toHaveLength(2);
});

test("the owner keeps their mail private with one switch", async () => {
  const changes = shown(Promise.resolve([mine]));
  fireEvent.click(
    await screen.findByRole("switch", { name: "Keep my mail private" }),
  );
  await waitFor(() => expect(changes).toEqual(["private mb_1 true"]));
  expect(
    screen
      .getByRole("switch", { name: "Keep my mail private" })
      .getAttribute("aria-checked"),
  ).toBe("true");
});

test("no mailbox yet says how mail reaches contacts", async () => {
  shown(Promise.resolve([]));
  expect(await screen.findByText("No mailbox is connected yet")).toBeTruthy();
});

test("a list that cannot be read says so", async () => {
  shown(Promise.reject(new Error("down")));
  expect(
    await screen.findByText("The mailboxes could not be read."),
  ).toBeTruthy();
});

test("a mailbox that has to be signed in to again says why", async () => {
  shown(
    Promise.resolve([
      { ...mine, status: "error", problem: "Google signed this mailbox out." },
    ]),
  );
  expect(
    await screen.findByText("Google signed this mailbox out."),
  ).toBeTruthy();
  expect(screen.getByText("Sign in again")).toBeTruthy();
});
