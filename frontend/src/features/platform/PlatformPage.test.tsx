import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { BrowserRouter, MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError } from "../../types/api";
import { platformApi } from "./api";
import { PlatformPage } from "./PlatformPage";
import { PlatformOnboardingPage } from "./PlatformOnboardingPage";

vi.mock("./api", () => ({ platformApi: { get: vi.fn(), post: vi.fn(), put: vi.fn(), patch: vi.fn(), logout: vi.fn() } }));
const owner = { id: "owner", name: "Proprietário fictício", role: "PLATFORM_OWNER" };
const org = { id: "company-a", legal_name: "Empresa Aurora", display_name: "Aurora", status: "PENDING", test_only: false, test_access_expires_at: null };
function show(element = <PlatformPage />) { return render(<MemoryRouter initialEntries={[window.location.pathname + window.location.hash]}>{element}</MemoryRouter>); }
beforeEach(() => { vi.resetAllMocks(); window.history.replaceState({}, "", "/platform"); });

describe("painel global funcional", () => {
  it("pede senha e MFA sem herdar uma sessão ADMIN", async () => {
    vi.mocked(platformApi.get).mockRejectedValue(new ApiError("PLATFORM_AUTH_REQUIRED", "Sessão global ausente", [], 401));
    vi.mocked(platformApi.post).mockRejectedValue(new Error("Acesso exclusivo do proprietário"));
    show();
    fireEvent.change(await screen.findByLabelText("E-mail"), { target: { value: "comum@example.test" } });
    fireEvent.change(screen.getByLabelText("Senha"), { target: { value: "Senha privada!2026" } });
    fireEvent.change(screen.getByLabelText("Código de verificação ou recuperação"), { target: { value: "123456" } });
    fireEvent.click(screen.getByRole("button", { name: "Entrar no painel" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Acesso exclusivo");
    expect(platformApi.post).toHaveBeenCalledWith("/session", { email: "comum@example.test", password: "Senha privada!2026", code: "123456" });
    expect(screen.queryByRole("heading", { name: "Painel da plataforma" })).not.toBeInTheDocument();
  });

  it("mostra indicadores da API e cria uma empresa real pendente", async () => {
    vi.mocked(platformApi.get).mockImplementation(async (path) => {
      if (path === "/me") return owner;
      if (path === "/dashboard") return { organizations: { ACTIVE: 2, SUSPENDED: 1 }, memberships: {}, registration_requests: {}, queue: {}, test_mode: true };
      return [];
    });
    vi.mocked(platformApi.post).mockResolvedValue(org);
    show();
    await screen.findByRole("heading", { name: "Painel da plataforma" });
    expect(await screen.findByText("Ativo", { selector: "dt" })).toBeInTheDocument();
    expect(screen.getByText("2")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Empresas e acessos" }));
    fireEvent.click(await screen.findByRole("button", { name: "Cadastrar empresa" }));
    fireEvent.change(await screen.findByLabelText("Razão social"), { target: { value: "Empresa Aurora" } });
    fireEvent.change(screen.getByLabelText("Nome de exibição"), { target: { value: "Aurora" } });
    fireEvent.click(screen.getByRole("button", { name: "Salvar empresa" }));
    await waitFor(() => expect(platformApi.post).toHaveBeenCalledWith("/organizations", expect.objectContaining({ legal_name: "Empresa Aurora", display_name: "Aurora" })));
    expect(await screen.findByText("Alteração registrada.")).toBeInTheDocument();
  });

  it("emite um convite seguro e bloqueia ações sem justificativa", async () => {
    vi.mocked(platformApi.get).mockImplementation(async (path) => path === "/me" ? owner : path.startsWith("/organizations?") ? [org] : path === "/dashboard" ? { organizations: {}, memberships: {}, registration_requests: {}, queue: {}, test_mode: true } : []);
    vi.mocked(platformApi.post).mockResolvedValue({ token: "random-test-token-only", expires_at: "2027-01-01" });
    show(); await screen.findByRole("heading", { name: "Painel da plataforma" });
    fireEvent.click(screen.getByRole("button", { name: "Empresas e acessos" }));
    fireEvent.click(await screen.findByRole("button", { name: "Acessos e convites" }));
    fireEvent.change(await screen.findByLabelText("E-mail do destinatário"), { target: { value: "admin@example.test" } });
    fireEvent.change(screen.getByLabelText("Justificativa para convites e alterações"), { target: { value: "curta" } });
    fireEvent.click(screen.getByRole("button", { name: "Emitir convite" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("justificativa");
    expect(platformApi.post).not.toHaveBeenCalled();
    fireEvent.change(screen.getByLabelText("Justificativa para convites e alterações"), { target: { value: "Convite autorizado para testes" } });
    fireEvent.click(screen.getByRole("button", { name: "Emitir convite" }));
    expect((await screen.findByLabelText("Link de uso único") as HTMLInputElement).value).toContain("/platform/convite#invite=");
    expect(platformApi.post).toHaveBeenCalledWith("/organizations/company-a/invitations", expect.objectContaining({ email: "admin@example.test", role: "ADMIN" }));
    fireEvent.click(screen.getByRole("button", { name: "Ocultar link" }));
    expect(screen.queryByLabelText("Link de uso único")).not.toBeInTheDocument();
  });

  it("consome o convite recebido no fragmento sem persistir token no endereço", async () => {
    window.history.replaceState({}, "", "/platform/convite#invite=fixture-secret-invitation");
    vi.mocked(platformApi.post).mockResolvedValue({ message: "Vínculo aceito" });
    render(<BrowserRouter><PlatformOnboardingPage /></BrowserRouter>);
    fireEvent.change(await screen.findByLabelText("Nome completo"), { target: { value: "Pessoa fictícia" } });
    expect(window.location.hash).toBe("");
    fireEvent.change(screen.getByLabelText("Senha atual ou nova"), { target: { value: "Frase privada de testes!2026" } });
    fireEvent.click(screen.getByRole("button", { name: "Aceitar convite" }));
    expect(await screen.findByRole("status")).toHaveTextContent("Vínculo aceito");
    expect(platformApi.post).toHaveBeenCalledWith("/public/invitations/accept", expect.objectContaining({ token: "fixture-secret-invitation", name: "Pessoa fictícia" }));
    expect(screen.queryByRole("button", { name: "Aceitar convite" })).not.toBeInTheDocument();
  });
});

it("sem link privado não oferece cadastro nem aceite", () => {
  show(<PlatformOnboardingPage />);
  expect(screen.getByText(/Abra o link privado/)).toBeInTheDocument();
  expect(screen.queryByRole("button")).not.toBeInTheDocument();
  expect(platformApi.get).not.toHaveBeenCalled();
});

it("recupera o formulário após timeout da autenticação", async () => {
  vi.mocked(platformApi.get).mockRejectedValue(new ApiError("PLATFORM_AUTH_REQUIRED", "Sessão ausente", [], 401));
  vi.mocked(platformApi.post).mockRejectedValue(new ApiError("PLATFORM_TIMEOUT", "O servidor demorou para responder."));
  show();
  const button = await screen.findByRole("button", { name: "Entrar no painel" });
  fireEvent.change(screen.getByLabelText("E-mail"), { target: { value: "owner@example.test" } });
  fireEvent.change(screen.getByLabelText("Senha"), { target: { value: "Senha privada!2026" } });
  fireEvent.change(screen.getByLabelText("Código de verificação ou recuperação"), { target: { value: "123456" } });
  fireEvent.click(button);
  expect(await screen.findByRole("alert")).toHaveTextContent("demorou para responder");
  expect(button).toBeEnabled();
});
