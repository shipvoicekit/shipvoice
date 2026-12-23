import "@testing-library/jest-dom/vitest";
import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { SignInAppProps } from "@shipvoice/sdk-ui";
import { fakeHost, WithHost } from "@shipvoice/sdk-ui/testing";
import { useEffect } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import ui, {
  GoogleCalendar,
  type CalendarPerson,
  type TeamCalendarActions,
} from "../src/index.js";

const KAI: CalendarPerson = {
  id: "p1",
  name: "Kai Moss",
  color: "#0a7",
  connection: null,
};
const SAM: CalendarPerson = {
  id: "p2",
  name: "Sam Reed",
  color: "#07a",
  connection: { account: "sam@example.com" },
};

const api = {
  read: vi.fn<TeamCalendarActions["read"]>(),
  appReady: vi.fn<TeamCalendarActions["appReady"]>(),
  useGoogle: vi.fn<TeamCalendarActions["useGoogle"]>(),
  connect: vi.fn<TeamCalendarActions["connect"]>(),
  signInLink: vi.fn<TeamCalendarActions["signInLink"]>(),
  addPeople: vi.fn<TeamCalendarActions["addPeople"]>(),
};

function App({ onReady }: SignInAppProps) {
  useEffect(() => onReady(true), [onReady]);
  return <p>The Google app</p>;
}

function draw() {
  const host = fakeHost({
    connection: null,
    actions: { teamCalendars: api },
    SignInApp: App,
  });
  render(
    <WithHost host={host}>
      <GoogleCalendar />
    </WithHost>,
  );
  return host;
}

beforeEach(() => {
  vi.resetAllMocks();
  api.read.mockResolvedValue({ provider: "google", people: [KAI, SAM] });
  api.appReady.mockResolvedValue(true);
});
afterEach(cleanup);

describe("Google Calendar's page", () => {
  it("draws the whole page, and lists its tools first", () => {
    expect(ui.id).toBe("google_calendar");
    expect(ui.Page).toBe(GoogleCalendar);
    draw();
    expect(screen.getByText("find_free_slots")).toBeVisible();
  });

  it("says who is connected, and connects someone who is not", async () => {
    api.connect.mockResolvedValue({
      url: null,
      person: { ...KAI, connection: { account: "kai@example.com" } },
    });
    const host = draw();
    expect(await screen.findByText("Connected")).toBeVisible();
    await userEvent.click(screen.getByRole("tab", { name: "Team" }));
    expect(screen.getByText("1 of 2 connected")).toBeVisible();
    await userEvent.click(
      screen.getByRole("button", {
        name: "Connect Kai Moss's Google Calendar",
      }),
    );
    expect(
      await screen.findByText("Connected as kai@example.com"),
    ).toBeVisible();
    expect(host.toasts).toEqual([
      { kind: "success", message: "Kai Moss's Google Calendar is connected" },
    ]);
  });

  it("copies a link the person signs in with", async () => {
    api.signInLink.mockResolvedValue("https://example.com/sign-in");
    const user = userEvent.setup();
    draw();
    await user.click(screen.getByRole("tab", { name: "Team" }));
    await user.click(
      await screen.findByRole("button", {
        name: "Copy a sign-in link for Kai Moss",
      }),
    );
    expect(await navigator.clipboard.readText()).toBe(
      "https://example.com/sign-in",
    );
  });

  it("starts with the Google app when it is not set up", async () => {
    api.read.mockResolvedValue({ provider: null, people: [] });
    api.appReady.mockResolvedValue(false);
    draw();
    const connect = screen.getByRole("button", { name: "Connect" });
    await vi.waitFor(() => expect(connect).toBeEnabled());
    await userEvent.click(connect);
    expect(screen.getByText("The Google app")).toBeVisible();
  });

  it("then makes Google the client's calendar, and opens the team", async () => {
    api.read
      .mockResolvedValueOnce({ provider: null, people: [] })
      .mockResolvedValue({ provider: "google", people: [] });
    draw();
    const connect = screen.getByRole("button", { name: "Connect" });
    await vi.waitFor(() => expect(connect).toBeEnabled());
    await userEvent.click(connect);
    expect(api.useGoogle).toHaveBeenCalledOnce();
    await userEvent.click(
      await screen.findByRole("button", { name: "Add people" }),
    );
    expect(api.addPeople).toHaveBeenCalledOnce();
  });

  it("asks for a client when none is open", async () => {
    api.read.mockResolvedValue(null);
    draw();
    await userEvent.click(screen.getByRole("tab", { name: "Team" }));
    expect(
      await screen.findByText("Open a client to set up its team calendars."),
    ).toBeVisible();
  });
});
