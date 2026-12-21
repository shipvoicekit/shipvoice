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

function shown(list: Promise<Mailbox[]>) {
  const changes: string[] = [];
  const host = fakeHost({
    connection: null,
    actions: {
      teamMailboxes: {
        list: () => list,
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
      <MailboxesPanel />
    </WithHost>,
  );
  return changes;
}

test("Gmail's page is one Mailboxes tab", () => {
  expect(gmail.id).toBe("gmail");
  expect(gmail.tabs?.map((t) => t.label)).toEqual(["Mailboxes"]);
});

test("each person's mailboxes are listed from the host", async () => {
  shown(Promise.resolve([mine, theirs]));
  expect(await screen.findByText("dana@agency.test")).toBeTruthy();
  expect(screen.getByText("You")).toBeTruthy();
  expect(screen.getByText("Private")).toBeTruthy();
  expect(screen.getByText(/Sam\. Not read yet/)).toBeTruthy();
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

test("outside ShipVoice the tab says where mailboxes live", () => {
  render(
    <WithHost host={fakeHost({ connection: null })}>
      <MailboxesPanel />
    </WithHost>,
  );
  expect(screen.getByText("Mailboxes live in ShipVoice")).toBeTruthy();
});
