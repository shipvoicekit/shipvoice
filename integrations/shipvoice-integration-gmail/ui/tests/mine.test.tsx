import { fireEvent, render, screen } from "@testing-library/react";
import { WithHost, fakeHost } from "@shipvoice/sdk-ui/testing";
import { Mine } from "../src/mine.js";
import type { Mailbox } from "../src";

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

function shown(list: Mailbox[], connect: () => Promise<string>) {
  const host = fakeHost({
    connection: null,
    actions: {
      teamMailboxes: {
        list: () => Promise.resolve(list),
        overview: () => Promise.reject(new Error("unused")),
        readNow: () => Promise.resolve(),
        remove: () => Promise.resolve(),
        setPrivate: () => Promise.resolve(),
        setAgentUse: () => Promise.resolve(),
        connect,
      },
    },
  });
  render(
    <WithHost host={host}>
      <Mine />
    </WithHost>,
  );
}

test("a person sees their own mailboxes, not a teammate's", async () => {
  shown(
    [box("a", "dana@agency.test", true), box("b", "sam@agency.test", false)],
    () => Promise.reject(new Error("unused")),
  );
  expect(await screen.findByText("dana@agency.test")).toBeTruthy();
  expect(screen.queryByText("sam@agency.test")).toBeNull();
  expect(
    screen.getByRole("button", { name: "Connect another Gmail" }),
  ).toBeTruthy();
});

test("someone with none connects their first, and is told why when it cannot start", async () => {
  shown([box("b", "sam@agency.test", false)], () =>
    Promise.reject(new Error("Ask the agency's Owner to add its Google app.")),
  );
  fireEvent.click(
    await screen.findByRole("button", { name: "Connect a Gmail" }),
  );
  expect(
    await screen.findByText("Ask the agency's Owner to add its Google app."),
  ).toBeTruthy();
});
