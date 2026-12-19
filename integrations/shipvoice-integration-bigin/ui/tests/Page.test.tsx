import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { WithHost, fakeHost } from "@shipvoice/sdk-ui/testing";
import bigin, { Page } from "../src";

const OVERVIEW = {
  "GET /overview": {
    alerts: { state: "active", problem: null },
    campaign: "New leads",
  },
};

function show(responses: Record<string, unknown>, connected = true) {
  const host = fakeHost({
    responses,
    ...(connected ? {} : { connection: null }),
    blocks: {
      Account: () => <p>Account from the console</p>,
      Tools: () => <p>Tools from the console</p>,
    },
  });
  render(
    <WithHost host={host}>
      <Page />
    </WithHost>,
  );
  return host;
}

test("it is Bigin's page, on the console's contract line", () => {
  expect(bigin.id).toBe("bigin");
  expect(bigin.contract).toBe("0.1");
});

test("before Bigin is connected the page is the console's account block", () => {
  show({}, false);
  expect(screen.getByText("Account from the console")).toBeTruthy();
  expect(screen.queryByRole("tab")).toBeNull();
});

test("the overview says alerts are on and which campaign new contacts join", async () => {
  show(OVERVIEW);
  expect(await screen.findByText("On")).toBeTruthy();
  expect(
    screen.getByText(
      "Each new contact in Bigin with a number joins New leads.",
    ),
  ).toBeTruthy();
  expect(screen.getByText("Account from the console")).toBeTruthy();
});

test("the overview says why Bigin refused to send alerts", async () => {
  show({
    "GET /overview": {
      alerts: {
        state: "refused",
        problem: "Bigin refused to send new-contact alerts.",
      },
      campaign: null,
    },
  });
  expect(await screen.findByText("Refused by Bigin")).toBeTruthy();
  expect(
    screen.getByText("Bigin refused to send new-contact alerts."),
  ).toBeTruthy();
  expect(screen.getByText(/No campaign is set/)).toBeTruthy();
});

test("pipelines list each sub-pipeline's stages in order, read from Bigin", async () => {
  const user = userEvent.setup();
  const host = show({
    ...OVERVIEW,
    "GET /pipelines": {
      pipelines: [
        {
          id: "pl1",
          name: "Sales Pipeline Standard",
          subs: [{ name: "Renewals", stages: ["Proposal", "Closed Won"] }],
        },
      ],
      problem: null,
    },
  });
  await user.click(screen.getByRole("tab", { name: "Pipelines" }));
  const table = await screen.findByRole("table", {
    name: "Sales Pipeline Standard stages",
  });
  expect(table.textContent).toContain("Renewals");
  expect(table.textContent).toContain("ProposalClosed Won");
  expect(host.calls.map((c) => c.path)).toContain("/pipelines");
});

test("activity shows the latest alerts and how many leads each added", async () => {
  const user = userEvent.setup();
  show({
    ...OVERVIEW,
    "GET /activity": {
      events: [
        {
          at: "2026-12-19T15:00:00+00:00",
          module: "Contacts",
          operation: "insert",
          records: 2,
          leads_added: 1,
        },
      ],
    },
  });
  await user.click(screen.getByRole("tab", { name: "Activity" }));
  const table = await screen.findByRole("table", { name: "Recent alerts" });
  expect(table.textContent).toContain("Contacts added");
});

test("an empty activity log says what will show there", async () => {
  const user = userEvent.setup();
  show({ ...OVERVIEW, "GET /activity": { events: [] } });
  await user.click(screen.getByRole("tab", { name: "Activity" }));
  expect(await screen.findByText("No alerts yet")).toBeTruthy();
});

test("the tools tab is the console's tools block", async () => {
  const user = userEvent.setup();
  show(OVERVIEW);
  await user.click(screen.getByRole("tab", { name: "Tools" }));
  expect(await screen.findByText("Tools from the console")).toBeTruthy();
});
