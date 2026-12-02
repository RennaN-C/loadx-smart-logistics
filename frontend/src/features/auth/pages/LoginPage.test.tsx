import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { expect, it, vi } from "vitest";

import { useAuth } from "../hooks/useAuth";
import { LoginPage } from "./LoginPage";

vi.mock("../hooks/useAuth");
vi.mock("../components/BrandPanel", () => ({ BrandPanel: () => <div /> }));

it("mantém o login operacional sem expor o acesso administrativo global", () => {
  vi.mocked(useAuth).mockReturnValue({
    status: "unauthenticated",
    user: null,
    login: vi.fn(),
    updateUser: vi.fn(),
    logout: vi.fn(),
  });
  render(<MemoryRouter><LoginPage /></MemoryRouter>);

  expect(screen.getByRole("button", { name: "Entrar" })).toBeEnabled();
  expect(screen.getByRole("link", { name: "Esqueci minha senha" })).toHaveAttribute("href", "/password-recovery");
  expect(screen.queryByRole("link", { name: /Administração global LoadX/i })).not.toBeInTheDocument();
  expect(screen.queryAllByRole("link").some((link) => link.getAttribute("href")?.startsWith("/platform"))).toBe(false);
});
