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
      },
    },
  });
  render(
    <WithHost host={host}>
      <Connector />
    </WithHost>,
  );
  return { connect, setPrivate, remove };
}

const configure = async (address: string) =>
  fireEvent.click(
    await screen.findByRole("button", { name: `Configure ${address}` }),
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

test("a connected mailbox is one bar with Configure, and no second mailbox to add", async () => {
  // The founder, 2026-12-24: one person, one Gmail.
  shown([box("a", "dana@agency.test", true), theirs]);
  const bar = await screen.findByRole("listitem");
  expect(within(bar).getAllByRole("button")).toHaveLength(1);
  expect(screen.queryByRole("button", { name: /Connect/ })).toBeNull();
  expect(screen.queryByRole("dialog")).toBeNull();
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
  await configure("dana@agency.test");
  const popup = await screen.findByRole("dialog");
  fireEvent.click(
    within(popup).getByRole("switch", { name: "Keep my mail private" }),
  );
  expect(
    await within(popup).findByText("Connected, private to you"),
  ).toBeTruthy();
  expect(setPrivate).toHaveBeenCalledWith("a", true);

  fireEvent.click(within(popup).getByRole("button", { name: "Disconnect" }));
  const confirm = await screen.findByRole("alertdialog");
  expect(remove).not.toHaveBeenCalled();
  fireEvent.click(within(confirm).getByRole("button", { name: "Disconnect" }));
  await waitFor(() => expect(remove).toHaveBeenCalledWith("a"));
  expect(await screen.findByRole("button", { name: "Connect" })).toBeTruthy();
});
