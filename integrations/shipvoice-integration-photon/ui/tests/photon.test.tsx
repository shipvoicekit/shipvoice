import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { WithHost, fakeHost } from "@shipvoice/sdk-ui/testing";
import { vi } from "vitest";

import photon, { WhoAnswers, type PhotonSettings } from "../src";

const SETTINGS: PhotonSettings = {
  state: "active",
  problem: null,
  agent_id: null,
  channels: [],
};

// jsdom has no layout to scroll.
Element.prototype.scrollIntoView = () => undefined;

function show(settings: PhotonSettings | null, canChange = true) {
  const setAgent = vi.fn((agent_id: string | null) =>
    Promise.resolve({ ...SETTINGS, agent_id }),
  );
  const host = fakeHost({
    canChange,
    actions: {
      photon: {
        read: () => Promise.resolve(settings),
        agents: () => Promise.resolve([{ id: "a1", name: "Front desk" }]),
        setAgent,
      },
    },
  });
  render(
    <WithHost host={host}>
      <WhoAnswers />
    </WithHost>,
  );
  return setAgent;
}

test("Photon draws under the saved account, with no tabs of its own", () => {
  expect(photon.Account).toBe(WhoAnswers);
  expect(photon.tabs).toEqual([]);
});

test("an agent is picked to answer the lines", async () => {
  const setAgent = show(SETTINGS);
  const pick = await screen.findByRole("combobox", {
    name: "Agent that answers",
  });
  expect(pick.textContent).toBe("Nobody, the team answers in the Inbox");
  pick.focus();
  await userEvent.keyboard("{Enter}");
  await userEvent.click(
    await screen.findByRole("option", { name: "Front desk" }),
  );
  expect(setAgent).toHaveBeenCalledWith("a1");
});

test("a refusal says why, and offers no pick", async () => {
  show({ ...SETTINGS, state: "refused", problem: "No public address." });
  await screen.findByText("No public address.");
  expect(screen.queryByRole("combobox")).toBeNull();
});

test("someone who may not change it only reads it", async () => {
  show({ ...SETTINGS, channels: ["imessage", "sms"] }, false);
  const pick = await screen.findByRole("combobox");
  expect((pick as HTMLButtonElement).disabled).toBe(true);
  screen.getByText(/come in on iMessage and SMS/);
});
