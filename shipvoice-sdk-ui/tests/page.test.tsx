import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";

import { PageFrame, usePageTab } from "../src/index.js";
import { fakeHost, WithHost } from "../src/testing.js";

afterEach(cleanup);

const TABS = [
  { id: "calls", label: "Calls" },
  { id: "limits", label: "Limits" },
];

function Page() {
  const [tab, setTab] = usePageTab(["calls", "limits"]);
  return (
    <PageFrame name="Example" tabs={TABS} tab={tab} onTab={setTab}>
      The {tab} tab
    </PageFrame>
  );
}

it("draws its own header and tabs when the host has none", () => {
  render(
    <WithHost host={fakeHost()}>
      <Page />
    </WithHost>,
  );
  screen.getByRole("heading", { name: "Example" });
  expect(screen.getByRole("tabpanel", { name: "Calls" }).textContent).toBe("The calls tab");
  fireEvent.mouseDown(screen.getByRole("tab", { name: "Limits" }));
  expect(screen.getByRole("tabpanel", { name: "Limits" }).textContent).toBe("The limits tab");
});

it("uses the host's frame and address, and opens the first tab for an unknown one", () => {
  const useTab = vi.fn((): [string, () => void] => ["gone", () => undefined]);
  const host = fakeHost({
    useTab,
    Frame: ({ name, children }) => <main aria-label={`${name} in the console`}>{children}</main>,
  });
  render(
    <WithHost host={host}>
      <Page />
    </WithHost>,
  );
  expect(useTab).toHaveBeenCalledWith("calls");
  expect(screen.getByRole("main", { name: "Example in the console" }).textContent).toBe(
    "The calls tab",
  );
});
