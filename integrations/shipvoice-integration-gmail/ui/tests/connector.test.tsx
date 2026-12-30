import {
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { WithHost, fakeHost } from "@shipvoice/sdk-ui/testing";
import { vi } from "vitest";
import gmail, { type Mailbox } from "../src";

const Connector = gmail.Connector!;
const box = (id: string, address: string, mine: boolean): Mailbox => ({
  id,
  address,
  owner_id: id,
  mine,
  owner_name: "Sam",
  status: "connected",
  problem: null,
  last_read_at: null,
  can_send: true,
});
const theirs = box("b", "sam@agency.test", false);

function shown(list: Mailbox[], connect = vi.fn(() => Promise.resolve("#go"))) {
  const setPrivate = vi.fn(() => Promise.resolve());
  const remove = vi.fn(() => Promise.resolve());
  // The host answers what the mailbox may do now, as its sign-in allows.
  const setReadOnly = vi.fn((id: string, on: boolean) => {
    list = list.map((b) => (b.id === id ? { ...b, read_only: on } : b));
    return Promise.resolve();
  });
  const host = fakeHost({
    connection: null,
    actions: {
      teamMailboxes: {
        list: () => Promise.resolve(list),
        overview: () => Promise.reject(new Error("unused")),
        readNow: () => Promise.resolve(),
        remove,
        setPrivate,
        setAgentUse: () => Promise.resolve(),
        connect,
        ...{ setReadOnly },
      },
    },
  });
  render(
    <WithHost host={host}>
      <Connector />
    </WithHost>,
  );
  return { connect, setPrivate, setReadOnly, remove };
}

const menu = (address: string) =>
  fireEvent.keyDown(
    screen.getByRole("button", { name: `Options for ${address}` }),
    { key: "Enter" },
  );

test("someone with no mailbox connects theirs with one click", async () => {
  const { connect } = shown([theirs]);
  fireEvent.click(await screen.findByRole("button", { name: "Connect" }));
  expect(connect).toHaveBeenCalledOnce();
  expect(screen.queryByText("sam@agency.test")).toBeNull();
});

test("a sign-in that cannot start says why", async () => {
  shown(
    [],
    vi.fn(() => Promise.reject(new Error("Ask an owner to set it up."))),
  );
  fireEvent.click(await screen.findByRole("button", { name: "Connect" }));
  expect(await screen.findByText("Ask an owner to set it up.")).toBeTruthy();
});

test("a mailbox made read only stays connected and says so", async () => {
  const { setReadOnly } = shown([box("a", "dana@agency.test", true)]);
  await screen.findByText("Connected, shared with the team");
  menu("dana@agency.test");
  fireEvent.click(
    await screen.findByRole("menuitemcheckbox", {
      name: "Read only, never send",
    }),
  );
  expect(
    await screen.findByText("Connected, read only, shared with the team"),
  ).toBeTruthy();
  expect(setReadOnly).toHaveBeenCalledWith("a", true);
  expect(screen.queryByRole("button", { name: "Sign in again" })).toBeNull();
  menu("dana@agency.test");
  expect(
    await screen.findByRole("menuitemcheckbox", {
      name: "Agents may read this mailbox",
    }),
  ).toBeTruthy();
});

test("a sign-in that never allowed sending asks again once read only is off", async () => {
  shown([
    { ...box("a", "dana@agency.test", true), can_send: false, read_only: true },
  ]);
  await screen.findByText("Connected, read only, shared with the team");
  menu("dana@agency.test");
  fireEvent.click(
    await screen.findByRole("menuitemcheckbox", {
      name: "Read only, never send",
    }),
  );
  expect(
    await screen.findByRole("button", { name: "Sign in again" }),
  ).toBeTruthy();
});

test("a person keeps their own mailbox private, or takes it away", async () => {
  const { setPrivate, remove } = shown([
    box("a", "dana@agency.test", true),
    theirs,
  ]);
  expect(
    await screen.findByText("Connected, shared with the team"),
  ).toBeTruthy();
  expect(screen.queryByText("sam@agency.test")).toBeNull();
  menu("dana@agency.test");
  fireEvent.click(
    await screen.findByRole("menuitemcheckbox", {
      name: "Keep my mail private",
    }),
  );
  expect(await screen.findByText("Connected, private to you")).toBeTruthy();
  expect(setPrivate).toHaveBeenCalledWith("a", true);

  menu("dana@agency.test");
  fireEvent.click(await screen.findByRole("menuitem", { name: "Disconnect" }));
  const confirm = await screen.findByRole("alertdialog");
  expect(remove).not.toHaveBeenCalled();
  fireEvent.click(within(confirm).getByRole("button", { name: "Disconnect" }));
  await waitFor(() => expect(remove).toHaveBeenCalledWith("a"));
  expect(await screen.findByRole("button", { name: "Connect" })).toBeTruthy();
});
