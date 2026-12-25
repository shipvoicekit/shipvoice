import "@testing-library/jest-dom/vitest";
import { WithHost, fakeHost } from "@shipvoice/sdk-ui/testing";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, test, vi } from "vitest";

import setmore, {
  OverviewPanel,
  type SetmoreActions,
  type UpcomingAppointment,
} from "../src/index.js";

// The chart measures itself, which jsdom cannot.
globalThis.ResizeObserver ??= class {
  observe() {}
  unobserve() {}
  disconnect() {}
};

const CONSULT: UpcomingAppointment = {
  id: "1",
  name: "Ana Silva",
  title: "Consult",
  with: "Dana Ray",
  starts_at: "2027-01-05T15:00:00Z",
  contact_id: null,
};

function show(actions: Partial<SetmoreActions> = {}) {
  const all: SetmoreActions = {
    upcoming: async () => [],
    bookings: async () => ({
      days: [{ day: "2027-01-04", agents: 3, others: 2 }],
      agents: 3,
      others: 2,
      read_at: "2027-01-04T15:00:00Z",
    }),
    readNow: async () => undefined,
    ...actions,
  };
  render(
    <WithHost host={fakeHost({ actions: { setmore: all } })}>
      <OverviewPanel />
    </WithHost>,
  );
}

test("Setmore opens on Overview, and Settings holds the account", () => {
  expect(setmore.tabs?.map((t) => [t.label, t.account ?? false])).toEqual([
    ["Overview", false],
    ["Settings", true],
  ]);
});

test("Overview says who is coming up and who each appointment is with", async () => {
  show({ upcoming: async () => [CONSULT] });
  const row = await screen.findByRole("row", { name: /Ana Silva/ });
  expect(row).toHaveTextContent("Dana Ray");
  expect(screen.getByText("Booked by agents").nextSibling).toHaveTextContent(
    "3",
  );
});

test("reading Setmore now shows an appointment made since", async () => {
  let rows: UpcomingAppointment[] = [];
  const readNow = vi.fn(async () => {
    rows = [CONSULT];
  });
  show({ upcoming: async () => rows, readNow });
  expect(await screen.findByText("No appointments coming up")).toBeVisible();
  await userEvent.click(screen.getByRole("button", { name: "Read now" }));
  await waitFor(() => expect(screen.getByText("Ana Silva")).toBeVisible());
  expect(readNow).toHaveBeenCalledOnce();
});
