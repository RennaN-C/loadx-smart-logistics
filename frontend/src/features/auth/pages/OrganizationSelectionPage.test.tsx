import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { expect, it, vi } from "vitest";

import { useAuth } from "../hooks/useAuth";
import type { AuthContextValue } from "../types";
import { OrganizationSelectionPage } from "./OrganizationSelectionPage";

vi.mock("../hooks/useAuth");
vi.mock("../components/BrandPanel", () => ({ BrandPanel: () => <div /> }));

function setup(overrides: Partial<AuthContextValue> = {}) {
  const switchOrganization = vi.fn(async () => undefined);
  const logout = vi.fn(async () => undefined);
  vi.mocked(useAuth).mockReturnValue({
    status: "authenticated", user: null, login: vi.fn(), logout, updateUser: vi.fn(),
    activeOrganizationId: "a", switchOrganization,
    organizations: [
      { id: "a", displayName: "Empresa A", role: "ADMIN" },
      { id: "b", displayName: "Empresa B", role: "CHECKER" },
    ],
    ...overrides,
  });
  render(<MemoryRouter><OrganizationSelectionPage /></MemoryRouter>);
  return { switchOrganization, logout };
}

it("mostra as empresas elegíveis, seus papéis e a empresa atual", () => {
  const { switchOrganization } = setup();
  expect(screen.getByRole("button", { name: /Empresa A/ })).toHaveAttribute("aria-current", "true");
  expect(screen.getByText("Administrador")).toBeInTheDocument();
  expect(screen.getByText("Conferente")).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: /Empresa B/ }));
  expect(switchOrganization).toHaveBeenCalledWith("b");
  expect(screen.getByRole("button", { name: /Empresa A/ })).toBeDisabled();
  expect(screen.getByRole("button", { name: "Sair da conta" })).toBeDisabled();
});

it("permite tentar novamente após uma seleção recusada", async () => {
  const switchOrganization = vi.fn().mockRejectedValue(new Error("forbidden"));
  setup({ switchOrganization });
  fireEvent.click(screen.getByRole("button", { name: /Empresa B/ }));
  expect(await screen.findByRole("alert")).toHaveTextContent("Não foi possível selecionar");
  expect(screen.getByRole("button", { name: /Empresa B/ })).toBeEnabled();
});

it("permite sair mesmo sem organizações disponíveis", () => {
  const { logout } = setup({ organizations: [] });
  expect(screen.getByRole("alert")).toHaveTextContent("Nenhuma empresa disponível");
  fireEvent.click(screen.getByRole("button", { name: "Sair da conta" }));
  expect(logout).toHaveBeenCalledOnce();
});

it("mostra erro de logout e permite nova tentativa", async () => {
  const logout = vi.fn().mockRejectedValue(new Error("network"));
  setup({ logout });
  fireEvent.click(screen.getByRole("button", { name: "Sair da conta" }));
  await waitFor(() => expect(screen.getByRole("alert")).toHaveTextContent("Não foi possível sair"));
  expect(screen.getByRole("button", { name: "Sair da conta" })).toBeEnabled();
});
