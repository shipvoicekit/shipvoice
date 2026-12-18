import { defineIntegrationUI, IntegrationUIError, UI_CONTRACT_VERSION } from "../src";

const Page = () => null;

test("an integration's UI carries its id, page and the contract line", () => {
  const ui = defineIntegrationUI({ id: "bigin", Page });
  expect(ui.id).toBe("bigin");
  expect(ui.Page).toBe(Page);
  expect(ui.contract).toBe(UI_CONTRACT_VERSION);
  expect(Object.isFrozen(ui)).toBe(true);
});

test.each(["Bigin", "b", "1crm", "big-in", ""])("an id like '%s' is refused", (id) => {
  expect(() => defineIntegrationUI({ id, Page })).toThrow(IntegrationUIError);
});
