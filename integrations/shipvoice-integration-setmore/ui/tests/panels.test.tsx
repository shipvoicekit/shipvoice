import "@testing-library/jest-dom/vitest";
import { WithHost, fakeHost } from "@shipvoice/sdk-ui/testing";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, test, vi } from "vitest";

import setmore, {
  OverviewPanel,
  SettingsPanel,
  type RemindersActions,
  type RemindersState,
  type UpcomingAppointment,
} from "../src/index.js";

// Radix measures its switch, which jsdom cannot.
globalThis.ResizeObserver ??= class {
  observe() {}
  unobserve() {}
  disconnect() {}
};

const STATE: RemindersState = {
  on: false,
  agent_id: null,
  mailbox_id: null,
  reminders: [],
  agents: [{ id: "a1", name: "Reminders", number: "+15550100001" }],
  mailboxes: [],
};
const CALL = {
  id: "r1",
  channel: "call" as const,
  before: 2880,
  subject: "",
  body: "",
};

function show(
  Panel: () => React.JSX.Element,
  start: Partial<RemindersState> = {},
  rows: UpcomingAppointment[] = [],
) {
  let state = { ...STATE, ...start };
  const save = vi.fn<RemindersActions["save"]>(async (change) => {
    state = { ...state, ...change };
    return state;
  });
  const reminders: RemindersActions = {
    read: async () => state,
    save,
    upcoming: async () => rows,
    bookings: async () => ({ days: [], agents: 0, others: 0, read_at: null }),
    readNow: async () => undefined,
  };
  render(
    <WithHost host={fakeHost({ actions: { reminders } })}>
      <Panel />
    </WithHost>,
  );
  return save;
}

test("Setmore opens on Overview, and Settings holds the account", () => {
  expect(setmore.tabs?.map((t) => [t.label, t.account ?? false])).toEqual([
    ["Overview", false],
    ["Settings", true],
  ]);
});

test("reminders cannot be turned on until there is one and somebody to send it", async () => {
  show(SettingsPanel, { reminders: [CALL] });
  expect(
    await screen.findByText("Choose which agent calls and texts."),
  ).toBeVisible();
  expect(screen.getByRole("switch", { name: "Reminders" })).toBeDisabled();
});

test("turning reminders on saves only that", async () => {
  const save = show(SettingsPanel, { reminders: [CALL], agent_id: "a1" });
  await userEvent.click(
    await screen.findByRole("switch", { name: "Reminders" }),
  );
  expect(save).toHaveBeenCalledWith({ on: true });
  await waitFor(() =>
    expect(screen.getByRole("switch", { name: "Reminders" })).toBeChecked(),
  );
});

test("removing the last reminder turns them off", async () => {
  const save = show(SettingsPanel, {
    on: true,
    reminders: [CALL],
    agent_id: "a1",
  });
  await userEvent.click(
    await screen.findByRole("button", { name: /Configure Call/ }),
  );
  await userEvent.click(
    within(screen.getByRole("dialog")).getByRole("button", { name: "Remove" }),
  );
  expect(save).toHaveBeenCalledWith({ reminders: [], on: false });
});

test("Overview says who is coming up and where their reminders stand", async () => {
  const base = {
    title: "Consult",
    starts_at: "2027-01-05T15:00:00Z",
    contact_id: null,
    with: "Dana Ray",
  };
  show(OverviewPanel, {}, [
    { ...base, id: "1", name: "Ana", standing: "answered", next: null },
    {
      ...base,
      id: "2",
      name: "Bo",
      standing: "waiting",
      next: { channel: "text", at: "2027-01-04T15:00:00Z" },
    },
  ]);
  const ana = await screen.findByRole("row", { name: /Ana/ });
  expect(within(ana).getAllByText("Answered").length).toBeGreaterThan(0);
  expect(screen.getByRole("row", { name: /Bo/ })).toHaveTextContent("Text on");
});
