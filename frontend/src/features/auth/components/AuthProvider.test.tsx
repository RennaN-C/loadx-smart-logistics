import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { ApiError } from "../../../types/api";
import {
  getCurrentUser,
  getOrganizations,
  login as loginRequest,
  logout as logoutRequest,
} from "../api/authApi";
import { useAuth } from "../hooks/useAuth";
import type { AuthenticatedUser } from "../types";
import { AuthProvider } from "./AuthProvider";

vi.mock("../api/authApi", () => ({
  getCurrentUser: vi.fn(),
  getOrganizations: vi.fn(),
  login: vi.fn(),
  logout: vi.fn(),
}));

const USER: AuthenticatedUser = {
  id: "1",
  name: "Ana Souza",
  email: "ana@example.test",
  role: "ADMIN",
  active: true,
  createdAt: "2026-08-01T00:00:00Z",
};

function Probe() {
  const { status, user, login, logout, updateUser } = useAuth();

  return (
    <div>
      <span data-testid="status">{status}</span>
      <span data-testid="user">{user?.name ?? ""}</span>
      <button type="button" onClick={() => void login("ana@example.test", "senha-segura") }>
        login
      </button>
      <button type="button" onClick={() => updateUser({ ...USER, name: "Nome atualizado" })}>
        update profile
      </button>
      <button type="button" onClick={() => void logout()}>
        logout
      </button>
    </div>
  );
}

describe("AuthProvider", () => {
  beforeEach(() => {
    localStorage.clear();
    vi.mocked(getOrganizations).mockResolvedValue({ activeOrganizationId: "legacy",
      organizations: [{ id: "legacy", displayName: "Empresa de teste", role: "ADMIN" }] });
  });

  afterEach(() => {
    vi.resetAllMocks();
    localStorage.clear();
  });

  it("consulta /auth/me ao montar e resolve cookie ausente como unauthenticated", async () => {
    vi.mocked(getCurrentUser).mockRejectedValue(
      new ApiError("AUTH_INVALID_TOKEN", "Sessão inválida."),
    );

    render(
      <AuthProvider>
        <Probe />
      </AuthProvider>,
    );

    await waitFor(() => {
      expect(screen.getByTestId("status").textContent).toBe("unauthenticated");
    });
    expect(getCurrentUser).toHaveBeenCalledOnce();
    expect(localStorage.length).toBe(0);
  });

  it("restaura o usuário quando o cookie HttpOnly representa sessão válida", async () => {
    vi.mocked(getCurrentUser).mockResolvedValue(USER);

    render(
      <AuthProvider>
        <Probe />
      </AuthProvider>,
    );

    await waitFor(() => {
      expect(screen.getByTestId("status").textContent).toBe("authenticated");
    });
    expect(screen.getByTestId("user").textContent).toBe("Ana Souza");
  });

  it("usa o usuário devolvido pelo login sem persistir credencial", async () => {
    vi.mocked(getCurrentUser).mockRejectedValue(
      new ApiError("AUTH_INVALID_TOKEN", "Sessão inválida."),
    );
    vi.mocked(loginRequest).mockResolvedValue(USER);

    render(
      <AuthProvider>
        <Probe />
      </AuthProvider>,
    );
    await waitFor(() => {
      expect(screen.getByTestId("status").textContent).toBe("unauthenticated");
    });

    fireEvent.click(screen.getByRole("button", { name: "login" }));

    await waitFor(() => {
      expect(screen.getByTestId("status").textContent).toBe("authenticated");
    });
    expect(localStorage.length).toBe(0);
  });

  it("chama o logout revogável antes de limpar o estado local", async () => {
    vi.mocked(getCurrentUser).mockResolvedValue(USER);
    vi.mocked(logoutRequest).mockResolvedValue();

    render(
      <AuthProvider>
        <Probe />
      </AuthProvider>,
    );
    await waitFor(() => {
      expect(screen.getByTestId("status").textContent).toBe("authenticated");
    });

    fireEvent.click(screen.getByRole("button", { name: "logout" }));

    await waitFor(() => {
      expect(screen.getByTestId("status").textContent).toBe("unauthenticated");
    });
    expect(logoutRequest).toHaveBeenCalledOnce();
  });

  it("exige seleção após login com duas empresas elegíveis", async () => {
    vi.mocked(getCurrentUser).mockRejectedValue(new ApiError("AUTH_INVALID_TOKEN", "Sessão inválida."));
    vi.mocked(loginRequest).mockResolvedValue(USER);
    vi.mocked(getOrganizations).mockResolvedValue({ activeOrganizationId: "legacy", organizations: [
      { id: "legacy", displayName: "Empresa A", role: "ADMIN" },
      { id: "other", displayName: "Empresa B", role: "CHECKER" },
    ] });
    function ChoiceProbe() {
      const { organizationSelectionRequired, organizations, login } = useAuth();
      return <><span data-testid="choice">{String(organizationSelectionRequired)}</span>
        <span>{organizations?.[1]?.displayName}</span>
        <button type="button" onClick={() => void login("ana@example.test", "senha-segura")}>Entrar</button></>;
    }
    render(<AuthProvider><ChoiceProbe /></AuthProvider>);
    await waitFor(() => expect(screen.getByTestId("choice")).toHaveTextContent("false"));
    fireEvent.click(screen.getByRole("button", { name: "Entrar" }));
    await waitFor(() => expect(screen.getByTestId("choice")).toHaveTextContent("true"));
    expect(screen.getByText("Empresa B")).toBeInTheDocument();
  });
  it("recusa restauração quando o contexto organizacional não pode ser validado", async () => {
    vi.mocked(getCurrentUser).mockResolvedValue(USER);
    vi.mocked(getOrganizations).mockRejectedValue(new ApiError("AUTH_FORBIDDEN", "Vínculo indisponível."));
    render(<AuthProvider><Probe /></AuthProvider>);
    await waitFor(() => expect(screen.getByTestId("status")).toHaveTextContent(/^unauthenticated$/));
    expect(screen.getByTestId("user")).toBeEmptyDOMElement();
  });

  it("não autentica conclusão de MFA antes de validar a organização", async () => {
    vi.mocked(getCurrentUser).mockRejectedValue(new ApiError("AUTH_INVALID_TOKEN", "Sem sessão."));
    render(<AuthProvider><Probe /></AuthProvider>);
    await waitFor(() => expect(screen.getByTestId("status")).toHaveTextContent(/^unauthenticated$/));
    let resolveContext!: (value: Awaited<ReturnType<typeof getOrganizations>>) => void;
    vi.mocked(getOrganizations).mockReturnValue(new Promise((resolve) => { resolveContext = resolve; }));
    fireEvent.click(screen.getByRole("button", { name: "update profile" }));
    expect(screen.getByTestId("status")).toHaveTextContent(/^loading$/);
    expect(screen.getByTestId("user")).toBeEmptyDOMElement();
    await act(async () => resolveContext({ activeOrganizationId: "legacy", organizations: [
      { id: "legacy", displayName: "Empresa fictícia", role: "ADMIN" },
    ] }));
    expect(screen.getByTestId("status")).toHaveTextContent(/^authenticated$/);
  });

  it("remove a sessão local se a revalidação após editar o perfil falhar", async () => {
    vi.mocked(getCurrentUser).mockResolvedValue(USER);
    render(<AuthProvider><Probe /></AuthProvider>);
    await waitFor(() => expect(screen.getByTestId("status")).toHaveTextContent(/^authenticated$/));
    vi.mocked(getOrganizations).mockRejectedValue(new ApiError("AUTH_FORBIDDEN", "Vínculo revogado."));
    fireEvent.click(screen.getByRole("button", { name: "update profile" }));
    await waitFor(() => expect(screen.getByTestId("status")).toHaveTextContent(/^unauthenticated$/));
    expect(screen.getByTestId("user")).toBeEmptyDOMElement();
  });

});
