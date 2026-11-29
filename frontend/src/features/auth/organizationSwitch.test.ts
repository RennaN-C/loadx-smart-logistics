import { beforeEach, expect, it } from "vitest";

import { clearOrganizationBrowserState, forgetSelectedOrganization, rememberSelectedOrganization, wasOrganizationSelected } from "./organizationSwitch";

beforeEach(() => sessionStorage.clear());

it("remove referências de otimização ao trocar empresa e preserva preferências de interface", () => {
  sessionStorage.setItem("loadx:optimization-request:v1:actor", "pedido-a");
  sessionStorage.setItem("loadx:appearance", "dark");
  clearOrganizationBrowserState();
  expect(sessionStorage.getItem("loadx:optimization-request:v1:actor")).toBeNull();
  expect(sessionStorage.getItem("loadx:appearance")).toBe("dark");
});

it("registra apenas a escolha da empresa ativa nesta aba", () => {
  rememberSelectedOrganization("a");
  expect(wasOrganizationSelected("a")).toBe(true);
  expect(wasOrganizationSelected("b")).toBe(false);
  forgetSelectedOrganization();
  expect(wasOrganizationSelected("a")).toBe(false);
});
