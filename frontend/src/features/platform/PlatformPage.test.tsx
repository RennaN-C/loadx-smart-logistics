import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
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
    vi.mocked(platformApi.get).mockRejectedValue(new Error("Sessão global ausente"));
    vi.mocked(platformApi.post).mockRejectedValue(new Error("Acesso exclusivo do proprietário"));
    show();
    fireEvent.change(await screen.findByLabelText("Email da identidade existente"), { target: { value: "comum@example.test" } });
    fireEvent.change(screen.getByLabelText("Senha"), { target: { value: "Senha privada!2026" } });
    fireEvent.change(screen.getByLabelText("Código MFA ou de recuperação"), { target: { value: "123456" } });
    fireEvent.click(screen.getByRole("button", { name: "Entrar no painel global" }));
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
    expect(await screen.findByText("ACTIVE")).toBeInTheDocument();
    expect(screen.getByText("2")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Empresas e acessos" }));
    fireEvent.change(await screen.findByLabelText("Razão social"), { target: { value: "Empresa Aurora" } });
    fireEvent.change(screen.getByLabelText("Nome de exibição"), { target: { value: "Aurora" } });
    fireEvent.click(screen.getByRole("button", { name: "Salvar empresa" }));
    await waitFor(() => expect(platformApi.post).toHaveBeenCalledWith("/organizations", expect.objectContaining({ legal_name: "Empresa Aurora", display_name: "Aurora" })));
    expect(await screen.findByText("Operação concluída e registrada.")).toBeInTheDocument();
  });

  it("emite um convite seguro e bloqueia ações sem justificativa", async () => {
    vi.mocked(platformApi.get).mockImplementation(async (path) => path === "/me" ? owner : path.startsWith("/organizations?") ? [org] : path === "/dashboard" ? { organizations: {}, memberships: {}, registration_requests: {}, queue: {}, test_mode: true } : []);
    vi.mocked(platformApi.post).mockResolvedValue({ token: "random-test-token-only", expires_at: "2027-01-01" });
    show(); await screen.findByRole("heading", { name: "Painel da plataforma" });
    fireEvent.click(screen.getByRole("button", { name: "Empresas e acessos" }));
    fireEvent.click(await screen.findByRole("button", { name: "Suspender" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("justificativa");
    expect(platformApi.post).not.toHaveBeenCalled();
    fireEvent.change(screen.getByLabelText("Justificativa não secreta para ações administrativas"), { target: { value: "Convite autorizado para testes" } });
    fireEvent.click(screen.getByRole("button", { name: "Administradores e vínculos" }));
    fireEvent.change(await screen.findByLabelText("Email do destinatário"), { target: { value: "admin@example.test" } });
    fireEvent.click(screen.getByRole("button", { name: "Emitir convite seguro" }));
    expect((await screen.findByLabelText("Link de uso único") as HTMLInputElement).value).toContain("/platform/onboarding#invite=");
    expect(platformApi.post).toHaveBeenCalledWith("/organizations/company-a/invitations", expect.objectContaining({ email: "admin@example.test", role: "ADMIN" }));
    fireEvent.click(screen.getByRole("button", { name: "Ocultar link" }));
    expect(screen.queryByLabelText("Link de uso único")).not.toBeInTheDocument();
  });

  it("consome o convite recebido no fragmento sem persistir token no endereço", async () => {
    window.history.replaceState({}, "", "/platform/onboarding#invite=fixture-secret-invitation");
    vi.mocked(platformApi.post).mockResolvedValue({ message: "Vínculo aceito" });
    show(<PlatformOnboardingPage />);
    expect(window.location.hash).toBe("");
    fireEvent.change(screen.getByLabelText("Nome para uma nova conta"), { target: { value: "Pessoa fictícia" } });
    fireEvent.change(screen.getByLabelText("Senha atual ou nova"), { target: { value: "Frase privada de testes!2026" } });
    fireEvent.click(screen.getAllByRole("button", { name: "Aceitar convite" })[1]);
    expect(await screen.findByRole("status")).toHaveTextContent("Vínculo aceito");
    expect(platformApi.post).toHaveBeenCalledWith("/public/invitations/accept", expect.objectContaining({ token: "fixture-secret-invitation", name: "Pessoa fictícia" }));
    expect(screen.getByLabelText("Token recebido por canal privado")).toHaveValue("");
  });
});

it("a solicitação pública usa disponibilidade real e contato configurado", async () => {
  vi.mocked(platformApi.get).mockResolvedValue({ registration_open: true, support_contact: "suporte@example.test" });
  vi.mocked(platformApi.post).mockResolvedValue({ message: "Solicitação recebida para análise" });
  show(<PlatformOnboardingPage />);
  expect(await screen.findByText(/Solicitações abertas para análise\./)).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "Contato de suporte da plataforma" })).toHaveAttribute("href", "mailto:suporte@example.test");
  fireEvent.change(screen.getByLabelText("Razão social"), { target: { value: "Empresa solicitante Ltda" } });
  fireEvent.change(screen.getByLabelText("Nome da empresa"), { target: { value: "Empresa solicitante" } });
  fireEvent.change(screen.getByLabelText("Email de contato"), { target: { value: "cadastro@example.test" } });
  fireEvent.click(screen.getByRole("button", { name: "Enviar solicitação" }));
  expect(await screen.findByRole("status")).toHaveTextContent("Solicitação recebida");
  expect(platformApi.post).toHaveBeenCalledWith("/public/registrations", { legal_name: "Empresa solicitante Ltda", display_name: "Empresa solicitante", email: "cadastro@example.test" });
});
