import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { getIntegrationHealth } from "../features/settings/api/integrationHealthApi";
import { getCurrentUser, getOrganizations, login, logout } from "../features/auth/api/authApi";
import type { AuthenticatedUser, Role } from "../features/auth/types";
import { notifyIfSessionInvalidated } from "../services/api";
import { ApiError } from "../types/api";
import { App } from "./App";
import { listUsers } from "../features/users/api/usersApi";
import { listProfiles, permissionCatalog } from "../features/access-profiles/api/profilesApi";
import { makePage } from "../tests/makePage";
vi.mock("../features/settings/components/OutboxPanel", () => ({ OutboxPanel: () => <div>Fila persistente</div> }));

vi.mock("../features/notifications/api/notificationsApi", () => ({
  getUnreadCount: vi.fn(async () => 0),
  getNotificationPreferences: vi.fn(async () => ({ items: [] }).items),
}));
vi.mock("../features/users/api/usersApi");
vi.mock("../features/access-profiles/api/profilesApi");

vi.mock("../features/auth/api/authApi");
vi.mock("../features/settings/api/integrationHealthApi", () => ({ getIntegrationHealth: vi.fn(async () => ({ checked_at: "2026-10-10T00:00:00Z", correlation_id: "00000000-0000-0000-0000-000000000108", overall_status: "PARTIAL", components: [] })) }));
vi.mock("../features/platform/CompanyInvitationsPanel", () => ({ CompanyInvitationsPanel: () => <p>Convites da própria empresa</p> }));
vi.mock("../features/platform/SupportApprovalsPanel", () => ({ SupportApprovalsPanel: () => <p>Autorizações da própria empresa</p> }));
vi.mock("../features/settings/api/companyProfileApi", () => ({ getCompanyProfile: vi.fn(async () => null) }));
vi.mock("../features/dashboard/pages/DashboardPage", () => ({ DashboardPage: () => <h1>Início da operação</h1> }));

const USER: AuthenticatedUser = {
  id: "00000000-0000-0000-0000-000000000085", name: "Conta de teste",
  email: "admin@example.test", role: "ADMIN", active: true, createdAt: "2026-10-09T00:00:00Z",
};
const OTHER_ROLES: Role[] = ["LOGISTICS_MANAGER", "CHECKER", "DRIVER"];

beforeEach(() => {
  vi.resetAllMocks(); vi.mocked(getOrganizations).mockResolvedValue({ activeOrganizationId: "legacy", organizations: [{ id: "legacy", displayName: "Empresa fictícia", role: "ADMIN" }] });
  window.history.replaceState({}, "", "/settings");
  vi.mocked(getCurrentUser).mockResolvedValue(USER);
  vi.mocked(logout).mockResolvedValue(undefined);
});

function company() { return screen.getByRole("region", { name: "Dados da empresa" }); }

describe("OC85: navegação e autorização na aplicação", () => {
  it("ADMIN acessa a rota real e consulta o contexto da sessão sem buscar outra identidade", async () => {
    render(<App />);
    await screen.findByRole("heading", { name: "Configurações", level: 1 });
    const menu = screen.getByRole("navigation", { name: "Navegação principal" });
    expect(within(menu).getByRole("link", { name: "Configurações" })).toHaveAttribute("aria-current", "page");
    expect(company()).toBeVisible();
    expect(screen.getByRole("navigation", { name: "Seções de Configurações" })).toHaveTextContent("Dados da empresa");
    expect(screen.queryByRole("link", { name: "Conta e administração" })).not.toBeInTheDocument();
    expect(getCurrentUser).toHaveBeenCalledOnce();
    expect(login).not.toHaveBeenCalled();
    expect(screen.queryByRole("heading", { name: "Conta e administração" })).not.toBeInTheDocument();
  });

  it.each(OTHER_ROLES)("%s não vê Configurações e recebe acesso negado ao usar endereço direto", async (role) => {
    vi.mocked(getCurrentUser).mockResolvedValue({ ...USER, role });
    vi.mocked(getOrganizations).mockResolvedValue({ activeOrganizationId: "legacy", organizations: [{ id: "legacy", displayName: "Empresa fictícia", role }] });
    render(<App />);
    await screen.findByRole("heading", { name: "Acesso negado" });
    expect(screen.getByRole("alert")).toHaveTextContent("somente para administradores ativos");
    expect(screen.queryByRole("link", { name: "Configurações" })).not.toBeInTheDocument();
    expect(screen.queryByRole("region", { name: "Conta e administração" })).not.toBeInTheDocument();
    expect(getIntegrationHealth).not.toHaveBeenCalled();
    expect(screen.queryByText("Administração", { exact: true })).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("link", { name: "Voltar ao início" }));
    await screen.findByRole("heading", { name: "Início da operação" });
  });

  it("ADMIN chega pelo menu e marca somente Configurações como tela ativa", async () => {
    window.history.replaceState({}, "", "/");
    render(<App />);
    await screen.findByRole("heading", { name: "Início da operação" });
    fireEvent.click(screen.getByRole("link", { name: "Configurações" }));
    await screen.findByRole("heading", { name: "Configurações", level: 1 });
    expect(window.location.pathname).toBe("/settings");
    expect(screen.getByRole("link", { name: "Visão geral" })).not.toHaveAttribute("aria-current");
    expect(screen.getByRole("link", { name: "Configurações" })).toHaveAttribute("aria-current", "page");
  });

  it("aguarda restauração da sessão sem exibir menu ou dados administrativos", async () => {
    let restore!: (user: AuthenticatedUser) => void;
    vi.mocked(getCurrentUser).mockReturnValue(new Promise((resolve) => { restore = resolve; }));
    render(<App />);
    expect(screen.getByRole("status")).toHaveTextContent("Carregando");
    expect(screen.queryByText(USER.email)).not.toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Configurações" })).not.toBeInTheDocument();
    await act(async () => restore(USER));
    expect(screen.getByRole("heading", { name: "Configurações", level: 1 })).toBeInTheDocument();
  });

  it.each([
    new ApiError("AUTH_INVALID_TOKEN", "Sessão expirada", [], 401),
    new ApiError("AUTH_FORBIDDEN", "Acesso negado", [], 403),
    new ApiError("NETWORK_ERROR", "Sem conexão"),
  ])("falha de restauração (%s) segue login sem montar configurações", async (error) => {
    vi.mocked(getCurrentUser).mockRejectedValue(error);
    render(<App />);
    await screen.findByRole("button", { name: "Entrar" });
    expect(window.location.pathname).toBe("/login");
    expect(screen.queryByRole("region", { name: "Conta e administração" })).not.toBeInTheDocument();
    expect(window.history.state.usr.from.pathname).toBe("/settings");
  });

  it("administrador inativo não recebe conteúdo protegido", async () => {
    vi.mocked(getCurrentUser).mockResolvedValue({ ...USER, active: false });
    render(<App />);
    await screen.findByRole("heading", { name: "Acesso negado" });
    expect(screen.queryByText(USER.email)).not.toBeInTheDocument();
  });

  it("invalidação da sessão remove dados e redireciona para login", async () => {
    render(<App />);
    await screen.findByRole("heading", { name: "Configurações", level: 1 });
    act(() => notifyIfSessionInvalidated(new ApiError("AUTH_INVALID_TOKEN", "Sessão expirada", [], 401)));
    await screen.findByRole("button", { name: "Entrar" });
    expect(screen.queryByText(USER.email)).not.toBeInTheDocument();
    expect(window.location.pathname).toBe("/login");
  });

  it("sair das configurações reutiliza logout revogável e remove a página", async () => {
    render(<App />);
    await screen.findByRole("heading", { name: "Configurações", level: 1 });
    fireEvent.click(screen.getByRole("button", { name: "Sair" }));
    await screen.findByRole("button", { name: "Entrar" });
    expect(logout).toHaveBeenCalledOnce();
    expect(screen.queryByText(USER.email)).not.toBeInTheDocument();
  });

  it("mostra apenas seções úteis e preserva os alvos dos links administrativos", async () => {
    render(<App />);
    await screen.findByRole("heading", { name: "Configurações", level: 1 });
    const menu = screen.getByRole("navigation", { name: "Seções de Configurações" });
    expect(company()).toBeVisible();
    for (const [label, id] of [
      ["Dados da empresa", "settings-company"], ["Gestão de usuários", "settings-users"],
      ["Autorizações de suporte", "settings-support"],
    ]) {
      expect(within(menu).getByRole("link", { name: label })).toHaveAttribute("href", `/settings#${id}`);
      expect(document.getElementById(id)).not.toBeNull();
    }
    expect(within(menu).queryByRole("link", { name: "Conta e administração" })).not.toBeInTheDocument();
    expect(within(menu).queryByRole("link", { name: "Configurações do LoadX" })).not.toBeInTheDocument();
    await waitFor(() => expect(getCurrentUser).toHaveBeenCalledOnce());
  });

  it("ADMIN alterna uma única seção pelas abas com seleção na URL", async () => {
    render(<App />);
    await screen.findByRole("heading", { name: "Configurações", level: 1 });
    const menu = screen.getByRole("navigation", { name: "Seções de Configurações" });
    for (const [label, id] of [
      ["Dados da empresa", "settings-company"],
      ["Autorizações de suporte", "settings-support"],
    ]) {
      fireEvent.click(within(menu).getByRole("link", { name: label }));
      expect(window.location.hash).toBe(`#${id}`);
      expect(screen.getByRole("region", { name: label })).toBeVisible();
      expect(document.querySelectorAll(".settings-section:not([hidden])")).toHaveLength(1);
      expect(within(menu).getByRole("link", { name: label })).toHaveAttribute("aria-current", "location");
    }
  });

  it("link direto abre a seção correta; hash desconhecido volta para Dados da empresa", async () => {
    window.history.replaceState({}, "", "/settings#settings-company");
    const app = render(<App />);
    await screen.findByRole("heading", { name: "Configurações", level: 1 });
    expect(screen.getByRole("region", { name: "Dados da empresa" })).toBeVisible();
    expect(screen.queryByRole("region", { name: "Preferências" })).not.toBeInTheDocument();
    app.unmount();
    window.history.replaceState({}, "", "/settings#nao-existe");
    render(<App />);
    await screen.findByRole("heading", { name: "Configurações", level: 1 });
    expect(company()).toBeVisible();
  });

  it("preserva apenas seções administrativas, sem duplicar as preferências pessoais", async () => {
    render(<App />);
    await screen.findByRole("heading", { name: "Configurações", level: 1 });
    const nav = screen.getByRole("navigation", { name: "Seções de Configurações" });
    expect(await screen.findByRole("button", { name: "Cadastrar dados da empresa" })).toBeInTheDocument();
    expect(screen.getByText("Identificação da empresa")).toBeInTheDocument();
    expect(within(nav).queryByRole("link", { name: "Preferências" })).not.toBeInTheDocument();
    expect(within(nav).queryByRole("link", { name: "Configurações do LoadX" })).not.toBeInTheDocument();
  });

  it("redireciona links antigos de preferências ao Meu perfil, sem perder o acesso", async () => {
    window.history.replaceState({}, "", "/settings#settings-preferences");
    render(<App />);
    await screen.findByRole("heading", { name: "Meu perfil", level: 1 });
    expect(window.location.pathname).toBe("/account");
    expect(window.location.search).toBe("?tab=preferences");
    expect(screen.getByRole("radio", { name: /Automático/ })).toBeInTheDocument();
  });

});


it("OC112 integra o link antigo na gestão de usuários e remove a entrada duplicada", async () => {
  vi.mocked(listUsers).mockResolvedValue(makePage([]));
  vi.mocked(listProfiles).mockResolvedValue(makePage([]));
  vi.mocked(permissionCatalog).mockResolvedValue([]);
  window.history.replaceState({}, "", "/settings#settings-profiles");
  render(<App />);
  await screen.findByRole("tab", { name: "Perfis de acesso" });
  await waitFor(() => expect(window.location.hash).toBe("#settings-users-profiles"));
  const menu = screen.getByRole("navigation", { name: "Seções de Configurações" });
  expect(within(menu).queryByRole("link", { name: "Perfis e permissões" })).not.toBeInTheDocument();
  expect(within(menu).getByRole("link", { name: "Gestão de usuários" })).toHaveAttribute("aria-current", "location");
  expect(screen.getByRole("tab", { name: "Perfis de acesso" })).toHaveAttribute("aria-selected", "true");
  expect(listUsers).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("tab", { name: "Usuários" }));
  await screen.findByText("Nenhum usuário encontrado com estes filtros.");
  expect(window.location.hash).toBe("#settings-users");
});
