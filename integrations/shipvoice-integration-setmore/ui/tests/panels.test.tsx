import "@testing-library/jest-dom/vitest";
import { WithHost, fakeHost } from "@shipvoice/sdk-ui/testing";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, test, vi } from "vitest";

import setmore, {
  OverviewPanel,
  SettingsPanel,
  type Service,
  type Settings,
  type SetmoreActions,
  type UpcomingAppointment,
} from "../src/index.js";

// Radix's menu asks for these, which jsdom has not.
Element.prototype.hasPointerCapture ??= () => false;
Element.prototype.scrollIntoView ??= () => undefined;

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

const service = (
  id: string,
  title: string,
  cost: number,
  offer: Service["offer"],
): Service => ({
  id,
  title,
  minutes: 30,
  cost,
  currency: "USD",
  people: ["Dana Ray"],
  offer,
});

const SETTINGS: Settings = {
  services: [
    service("s1", "Haircut", 40, "book"),
    service("s2", "Colour", 120, "link"),
  ],
  booking_page: "https://acme.setmore.com",
  problem: null,
  refused: null,
};

function settings(after: Settings, before = SETTINGS) {
  const host = fakeHost({
    responses: { "GET /settings": before, "POST /settings": after },
  });
  render(
    <WithHost host={host}>
      <SettingsPanel />
    </WithHost>,
  );
  return host;
}

test("Settings lists every service, and changes what agents do with one", async () => {
  const host = settings({
    ...SETTINGS,
    services: [SETTINGS.services[0]!, service("s2", "Colour", 120, "off")],
  });
  const row = await screen.findByRole("row", { name: /Colour/ });
  expect(row).toHaveTextContent("Dana Ray");
  expect(row).toHaveTextContent("$120");
  const pick = screen.getByRole("combobox", { name: "Colour" });
  expect(pick).toHaveTextContent("Send link");

  await userEvent.click(pick);
  await userEvent.click(screen.getByRole("option", { name: "Don't offer" }));

  await waitFor(() =>
    expect(host.calls).toContainEqual({
      method: "POST",
      path: "/settings",
      body: { service: { id: "s2", offer: "off" } },
    }),
  );
  await waitFor(() => expect(pick).toHaveTextContent("Don't offer"));
});

test("a long list of services can be searched", async () => {
  const many = Array.from({ length: 12 }, (_, i) =>
    service(`m${i}`, `Treatment ${i}`, 10, "book"),
  );
  settings(SETTINGS, { ...SETTINGS, services: many });
  await userEvent.type(
    await screen.findByRole("searchbox", { name: "Search services" }),
    "treatment 11",
  );
  expect(screen.getAllByRole("combobox")).toHaveLength(1);
});

test("Settings saves another booking page", async () => {
  const next = "https://acme.setmore.com/paid";
  const host = settings({ ...SETTINGS, booking_page: next });
  const page = await screen.findByLabelText("Booking page");
  expect(screen.queryByRole("button", { name: "Save" })).toBeNull();
  await userEvent.clear(page);
  await userEvent.type(page, next);
  await userEvent.click(screen.getByRole("button", { name: "Save" }));

  await waitFor(() =>
    expect(host.calls).toContainEqual({
      method: "POST",
      path: "/settings",
      body: { booking_page: next },
    }),
  );
  await waitFor(() =>
    expect(screen.queryByRole("button", { name: "Save" })).toBeNull(),
  );
});
