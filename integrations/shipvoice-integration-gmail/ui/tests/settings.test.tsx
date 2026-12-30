import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { vi } from "vitest";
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

function shown(list: Promise<Mailbox[]>, more: object = {}) {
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
        ...more,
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

test("each person's mailbox is a row, with what they chose", async () => {
  shown(Promise.resolve([mine, theirs]));
  await screen.findByRole("table", { name: "Mailboxes" });
  const rows = screen.getAllByRole("row").slice(1);
  expect(rows[0]!.textContent).toContain(
    "dana@agency.testYouConnectedConnectedSharedNot yet",
  );
  expect(rows[1]!.textContent).toContain(
    "sam@agency.testSamConnectedConnectedPrivate",
  );
  // A host that cannot make a mailbox read only shows no switch for it.
  expect(screen.queryByRole("switch", { name: /Only read/ })).toBeNull();
});

test("an owner lets agents in, and an agency owner can only shut them out", async () => {
  const changes = shown(
    Promise.resolve([
      mine,
      { ...theirs, agents: true },
      { ...theirs, id: "mb_3", address: "lee@agency.test", can_remove: false },
    ]),
  );
  const named = (address: string) =>
    screen.findByRole<HTMLButtonElement>("switch", {
      name: `Agents may use ${address}`,
    });
  // Someone else's, which this person may not change.
  expect((await named("lee@agency.test")).disabled).toBe(true);

  fireEvent.click(await named("dana@agency.test"));
  await waitFor(() => expect(changes).toEqual(["agents mb_1 true"]));

  const sam = await named("sam@agency.test");
  await waitFor(() => expect(sam.disabled).toBe(false));
  fireEvent.click(sam);
  await waitFor(() => expect(changes).toContain("agents mb_2 false"));
  // Only its owner turns it back on.
  await waitFor(() => expect(sam.getAttribute("aria-checked")).toBe("false"));
  expect(sam.disabled).toBe(true);
});

test("an owner makes a teammate's mailbox read only, and a refusal changes nothing", async () => {
  const setReadOnly = vi
    .fn<(id: string, on: boolean) => Promise<void>>()
    .mockResolvedValueOnce()
    .mockRejectedValueOnce(new Error("down"));
  shown(
    Promise.resolve([
      { ...mine, mine: false },
      { ...theirs, read_only: false },
    ]),
    { setReadOnly },
  );
  const named = (address: string) =>
    screen.findByRole<HTMLButtonElement>("switch", {
      name: `Only read ${address}, never send from it`,
    });
  // Someone else's, which this person may not change.
  expect((await named("dana@agency.test")).disabled).toBe(true);

  const sam = await named("sam@agency.test");
  fireEvent.click(sam);
  await waitFor(() => expect(sam.getAttribute("aria-checked")).toBe("true"));
  expect(setReadOnly).toHaveBeenLastCalledWith("mb_2", true);

  await waitFor(() => expect(sam.disabled).toBe(false));
  fireEvent.click(sam);
  expect(await screen.findByText(/could not be changed/)).toBeTruthy();
  expect(sam.getAttribute("aria-checked")).toBe("true");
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
  expect(screen.getAllByText("Signed out")).toHaveLength(2);
});
