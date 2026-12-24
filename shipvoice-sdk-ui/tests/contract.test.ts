import { defineIntegrationUI, IntegrationUIError, UI_CONTRACT_VERSION } from "../src";

const Page = () => null;

test("an integration's UI carries its id, page and the contract line", () => {
  const ui = defineIntegrationUI({ id: "bigin", Page });
  expect(ui.id).toBe("bigin");
  expect(ui.Page).toBe(Page);
  expect(ui.contract).toBe(UI_CONTRACT_VERSION);
  expect(Object.isFrozen(ui)).toBe(true);
});

test("a name of one letter is an id, as X's is", () => {
  expect(defineIntegrationUI({ id: "x", Page: () => null }).id).toBe("x");
});

test.each(["Bigin", "1crm", "big-in", "", "a".repeat(41)])("an id like '%s' is refused", (id) => {
  expect(() => defineIntegrationUI({ id, Page })).toThrow(IntegrationUIError);
});

const Panel = () => null;

test("an integration's tabs sit between the console's own, in the order given", () => {
  const ui = defineIntegrationUI({
    id: "bigin",
    tabs: [
      { id: "sync", label: "Sync", Panel },
      { id: "pipelines", label: "Pipelines", Panel },
    ],
  });
  expect(ui.tabs?.map((t) => t.id)).toEqual(["sync", "pipelines"]);
  expect(ui.Page).toBeUndefined();
});

test("an integration with neither tabs nor a page is refused", () => {
  expect(() => defineIntegrationUI({ id: "bigin" })).toThrow(IntegrationUIError);
});

test.each(["tools", "account", "Sync"])("a tab id like '%s' is refused", (id) => {
  expect(() => defineIntegrationUI({ id: "bigin", tabs: [{ id, label: "X", Panel }] })).toThrow(
    IntegrationUIError,
  );
});

test("two tabs with one id are refused", () => {
  const tab = { id: "sync", label: "Sync", Panel };
  expect(() => defineIntegrationUI({ id: "bigin", tabs: [tab, tab] })).toThrow(IntegrationUIError);
});
