import { describe, expect, it, vi } from "vitest";

import { api } from "../../../services/api";
vi.mock("../../../services/api", () => ({ api: { get: vi.fn(), post: vi.fn() } }));

import { getOrganizations, login, mapUserFromDto, switchOrganization } from "./authApi";

describe("mapUserFromDto", () => {
  it("mapeia created_at para createdAt e preserva os demais campos", () => {
    const result = mapUserFromDto({
      id: "11111111-1111-1111-1111-111111111111",
      name: "Ana Souza",
      email: "ana@example.test",
      role: "LOGISTICS_MANAGER",
      active: true,
      created_at: "2026-08-01T12:00:00Z",
    });

    expect(result).toEqual({
      id: "11111111-1111-1111-1111-111111111111",
      name: "Ana Souza",
      email: "ana@example.test",
      role: "LOGISTICS_MANAGER",
      active: true,
      createdAt: "2026-08-01T12:00:00Z",
    });
  });
});

it("não transforma desafio MFA em usuário autenticado", async () => {
  vi.mocked(api.post).mockResolvedValue({ data: { challenge_token: "restricted", purpose: "LOGIN", expires_at: "2026-10-13T12:05:00Z" } });
  await expect(login("conta@example.test", "senha-local-segura")).rejects.toMatchObject({ challenge: { challenge_token: "restricted", purpose: "LOGIN" } });
});

it("lista empresas elegíveis conforme o servidor", async () => {
  vi.mocked(api.get).mockResolvedValue({ data: { active_organization_id: "a", organizations: [
    { id: "a", display_name: "Empresa A", role: "ADMIN" },
    { id: "b", display_name: "Empresa B", role: "CHECKER" },
  ] } });
  expect(await getOrganizations()).toEqual({ activeOrganizationId: "a", organizations: [
    { id: "a", displayName: "Empresa A", role: "ADMIN" },
    { id: "b", displayName: "Empresa B", role: "CHECKER" },
  ] });
  expect(api.get).toHaveBeenCalledWith("/auth/organizations");
});

it("troca empresa pelo endpoint autenticado", async () => {
  vi.mocked(api.post).mockResolvedValue({ data: { active_organization_id: "b", organizations: [] } });
  await expect(switchOrganization("b")).resolves.toMatchObject({ activeOrganizationId: "b" });
  expect(api.post).toHaveBeenCalledWith("/auth/organizations/switch", { organization_id: "b" });
});
