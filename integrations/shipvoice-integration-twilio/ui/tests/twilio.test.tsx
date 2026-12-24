import { fireEvent, render, screen, within } from "@testing-library/react";
import {
  WithHost,
  fakeHost,
  sampleConnection,
} from "@shipvoice/sdk-ui/testing";
import { beforeEach, vi } from "vitest";
import type { ComponentType } from "react";

import twilio, {
  BuyNumber,
  Numbers,
  type NumberOffer,
  type PhoneNumber,
  type TwilioActions,
} from "../src";

const api = {
  numbers: vi.fn<TwilioActions["numbers"]>(),
  search: vi.fn<TwilioActions["search"]>(),
  buy: vi.fn<TwilioActions["buy"]>(),
  trunks: vi.fn<TwilioActions["trunks"]>(),
  setRecording: vi.fn<TwilioActions["setRecording"]>(),
};

const OFFER: NumberOffer = {
  number: "+14165550100",
  country: "CA",
  type: "local",
  locality: "Toronto",
  voice: true,
  sms: false,
  mms: false,
  monthly_price: "1.15",
  currency: "USD",
  requirement: "",
};
const NUMBER: PhoneNumber = {
  number: "+14165550101",
  label: "Front desk",
  country: "CA",
  type: "local",
  voice: true,
  sms: false,
  mms: false,
  points: "agent",
  answering: true,
  monthly_price: "1.15",
  currency: "USD",
};

function show(Tab: ComponentType, canChange = true) {
  const host = fakeHost({
    connection: { ...sampleConnection, id: "a1", name: "Main" },
    actions: { twilio: api },
    canChange,
  });
  render(
    <WithHost host={host}>
      <Tab />
    </WithHost>,
  );
}

// jsdom has no layout to observe.
vi.stubGlobal(
  "ResizeObserver",
  class {
    observe() {}
    unobserve() {}
    disconnect() {}
  },
);

beforeEach(() => {
  vi.resetAllMocks();
  api.trunks.mockResolvedValue([]);
  api.search.mockResolvedValue([OFFER]);
  api.numbers.mockResolvedValue([NUMBER]);
});

test("Twilio adds Phone numbers and Buy a number", () => {
  expect(twilio.tabs?.map((t) => t.label)).toEqual([
    "Phone numbers",
    "Buy a number",
  ]);
});

test("the numbers of the account picked are listed", async () => {
  show(Numbers);
  const list = await screen.findByRole("list", { name: "Numbers" });
  within(list).getByText("+1 416 555 0101");
  within(list).getByText("US$1.15 a month");
  expect(api.numbers).toHaveBeenCalledWith("a1");
});

test("numbers that cannot be read say why", async () => {
  api.numbers.mockRejectedValue(new Error("Twilio refused the key."));
  show(Numbers);
  await screen.findByText("Twilio refused the key.");
});

test("buying asks first, and a second try is the same purchase", async () => {
  api.buy.mockRejectedValueOnce(new Error("The price moved."));
  api.buy.mockResolvedValue({ number: OFFER.number });
  show(BuyNumber);
  fireEvent.click(screen.getByRole("button", { name: "Search" }));
  fireEvent.click(await screen.findByRole("button", { name: "Buy" }));
  expect(api.buy).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "Buy number" }));
  await screen.findByText("The price moved.");
  fireEvent.click(screen.getByRole("button", { name: "Buy number" }));
  await screen.findByText(/is yours on Twilio account Main/);
  const [first, second] = api.buy.mock.calls;
  expect(first?.[0]).toBe("a1");
  expect(second?.[2]).toBe(first?.[2]);
});

test("someone who may not spend can search, not buy", async () => {
  show(BuyNumber, false);
  fireEvent.click(screen.getByRole("button", { name: "Search" }));
  const buy = await screen.findByRole("button", { name: "Buy" });
  expect((buy as HTMLButtonElement).disabled).toBe(true);
});

test("a trunk records every call only once that is confirmed", async () => {
  const trunk = {
    sid: "TK1",
    name: "main",
    mode: "do-not-record",
    numbers: [
      { number: "+14165550101", agent_name: "Front desk", agent_records: true },
    ],
  };
  api.trunks.mockResolvedValue([trunk]);
  api.setRecording.mockResolvedValue([
    { ...trunk, mode: "record-from-answer" },
  ]);
  show(Numbers);
  fireEvent.click(
    await screen.findByRole("switch", { name: "Record every call on main" }),
  );
  const dialog = await screen.findByRole("alertdialog");
  expect(api.setRecording).not.toHaveBeenCalled();
  fireEvent.click(
    within(dialog).getByRole("button", { name: "Record every call" }),
  );
  await screen.findByRole("radio", { name: "Each side apart" });
  expect(api.setRecording).toHaveBeenCalledWith(
    "a1",
    "TK1",
    "record-from-answer",
  );
});
