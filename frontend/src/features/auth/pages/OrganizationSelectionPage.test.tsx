import { fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { expect, it, vi } from "vitest";

import { useAuth } from "../hooks/useAuth";
import { OrganizationSelectionPage } from "./OrganizationSelectionPage";

vi.mock("../hooks/useAuth");
vi.mock("../components/BrandPanel", () => ({ BrandPanel: () => <div /> }));

it("mostra as empresas elegíveis e solicita a troca escolhida", () => {
  const switchOrganization = vi.fn(async () => undefined);
  vi.mocked(useAuth).mockReturnValue({
    status: "authenticated", user: null, login: vi.fn(), logout: vi.fn(), updateUser: vi.fn(),
    activeOrganizationId: "a", switchOrganization,
    organizations: [
      { id: "a", displayName: "Empresa A", role: "ADMIN" },
      { id: "b", displayName: "Empresa B", role: "CHECKER" },
    ],
  });
  render(<MemoryRouter><OrganizationSelectionPage /></MemoryRouter>);
  expect(screen.getByRole("button", { name: /Empresa A/ })).toHaveAttribute("aria-current", "true");
  fireEvent.click(screen.getByRole("button", { name: /Empresa B/ }));
  expect(switchOrganization).toHaveBeenCalledWith("b");
});
