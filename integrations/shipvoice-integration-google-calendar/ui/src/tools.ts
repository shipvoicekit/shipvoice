/**
 * The tools a Google Calendar project gives its agents (the founder,
 * 2026-12-12): each one names the person whose calendar it reads or books,
 * because a team has one calendar per person. The same six run on every
 * calendar (agent/plugins/tools/team_calendar.py).
 */
import type { ProvidedTool } from "@shipvoice/sdk-ui";

type Param = ProvidedTool["params"][number];

const PERSON: Param = {
  name: "person",
  type: "text",
  does: "The person on the team whose calendar it is, as list_people names them.",
  required: true,
};

function tool(
  id: string,
  name: string,
  does: string,
  access: "read" | "write",
  params: Param[],
): ProvidedTool {
  return {
    id,
    name,
    does,
    access,
    runs: "agent",
    params,
    planned: false,
    billed: false,
    agents: [],
  };
}

export const GOOGLE_CALENDAR_TOOLS: ProvidedTool[] = [
  tool(
    "list_people",
    "Who can be booked",
    "List the people on the team whose calendars agents can book.",
    "read",
    [],
  ),
  tool(
    "find_free_slots",
    "Find open times",
    "Read a person's open times on a day.",
    "read",
    [
      PERSON,
      {
        name: "date",
        type: "date",
        does: "The day to look at. Today if left out.",
        required: false,
      },
      {
        name: "duration_minutes",
        type: "number",
        does: "How long the booking runs. 30 if left out.",
        required: false,
      },
    ],
  ),
  tool(
    "book_appointment",
    "Book on that person's calendar",
    "Book the time the caller agreed on that person's calendar, and keep it in Appointments.",
    "write",
    [
      PERSON,
      {
        name: "start",
        type: "datetime",
        does: "When it starts.",
        required: true,
      },
      {
        name: "duration_minutes",
        type: "number",
        does: "How long it runs. 30 if left out.",
        required: false,
      },
      {
        name: "name",
        type: "text",
        does: "The caller's name.",
        required: true,
      },
      {
        name: "phone",
        type: "text",
        does: "The caller's number.",
        required: false,
      },
      {
        name: "email",
        type: "text",
        does: "The caller's email, read back to them.",
        required: false,
      },
      {
        name: "note",
        type: "text",
        does: "What it is about.",
        required: false,
      },
    ],
  ),
  tool(
    "find_appointment",
    "Find the caller's bookings",
    "Read the caller's upcoming bookings, by their number or name.",
    "read",
    [
      {
        name: "phone",
        type: "text",
        does: "The caller's number.",
        required: false,
      },
      {
        name: "name",
        type: "text",
        does: "The caller's name.",
        required: false,
      },
      {
        ...PERSON,
        required: false,
        does: "Only bookings on this person's calendar.",
      },
    ],
  ),
  tool(
    "move_appointment",
    "Move a booking",
    "Move the caller's booking to a time they agreed.",
    "write",
    [
      {
        name: "appointment_id",
        type: "text",
        does: "The booking, as find_appointment gives it.",
        required: true,
      },
      {
        name: "start",
        type: "datetime",
        does: "The new start.",
        required: true,
      },
    ],
  ),
  tool(
    "cancel_appointment",
    "Cancel a booking",
    "Cancel the caller's booking once they say yes.",
    "write",
    [
      {
        name: "appointment_id",
        type: "text",
        does: "The booking, as find_appointment gives it.",
        required: true,
      },
      {
        name: "reason",
        type: "text",
        does: "Why, in the caller's words.",
        required: false,
      },
    ],
  ),
];
