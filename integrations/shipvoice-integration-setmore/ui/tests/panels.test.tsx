import "@testing-library/jest-dom/vitest";
import { WithHost, fakeHost } from "@shipvoice/sdk-ui/testing";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, test, vi } from "vitest";

import setmore, {
  OverviewPanel,
  SettingsPanel,
  type Settings,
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

test("Setmore opens on Overview, and Settings sits beside the account", () => {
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

const SETTINGS: Settings = {
  consult: { staff: "s1", service: "free" },
  people: [
    {
      id: "s1",
      name: "Dana Ray",
      consults: [{ id: "free", title: "Free consult" }],
    },
  ],
  paid_page: "https://acme.setmore.com",
  problem: null,
  refused: null,
};

test("Settings names the consult agents book, and saves another paid page", async () => {
  const next = "https://acme.setmore.com/paid";
  const host = fakeHost({
    responses: {
      "GET /settings": SETTINGS,
      "POST /settings": { ...SETTINGS, paid_page: next },
    },
  });
  render(
    <WithHost host={host}>
      <SettingsPanel />
    </WithHost>,
  );
  expect(
    await screen.findByRole("combobox", { name: "Consult agents book" }),
  ).toHaveTextContent("Free consult with Dana Ray");
  expect(screen.queryByRole("button", { name: "Save" })).toBeNull();

  const page = screen.getByLabelText("Paid consult page");
  await userEvent.clear(page);
  await userEvent.type(page, next);
  await userEvent.click(screen.getByRole("button", { name: "Save" }));

  await waitFor(() =>
    expect(host.calls).toContainEqual({
      method: "POST",
      path: "/settings",
      body: { paid_page: next },
    }),
  );
  await waitFor(() =>
    expect(screen.queryByRole("button", { name: "Save" })).toBeNull(),
  );
});
