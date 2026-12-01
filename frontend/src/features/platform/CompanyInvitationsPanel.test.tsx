import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { api } from "../../services/api";
import { CompanyInvitationsPanel } from "./CompanyInvitationsPanel";
import { SupportApprovalsPanel } from "./SupportApprovalsPanel";
vi.mock("../../services/api", () => ({ api: { get: vi.fn(), post: vi.fn() } }));
beforeEach(() => { vi.resetAllMocks(); vi.mocked(api.get).mockResolvedValue({ data: [] }); });

it("emite e oculta convite contextual sem aceitar organização pelo payload", async () => {
  vi.mocked(api.post).mockResolvedValue({ data: { token: "transient-test-token-only", expires_at: "2126-01-01" } });
  render(<CompanyInvitationsPanel />);
  fireEvent.change(screen.getByLabelText("Email a convidar"), { target: { value: "ficticio@example.test" } });
  fireEvent.change(screen.getByLabelText("Justificativa do convite ou revogação"), { target: { value: "Convite autorizado para testes" } });
  fireEvent.click(screen.getByRole("button", { name: "Emitir convite para esta empresa" }));
  const link = await screen.findByLabelText("Link privado de uso único");
  expect((link as HTMLInputElement).value).toContain("#invite=transient-test-token-only");
  expect(api.post).toHaveBeenCalledWith("/organization-invitations", { email: "ficticio@example.test", role: "CHECKER", reason: "Convite autorizado para testes" });
  fireEvent.click(screen.getByRole("button", { name: "Ocultar convite" }));
  expect(screen.queryByLabelText("Link privado de uso único")).not.toBeInTheDocument();
});

it("o ADMIN autoriza somente o pedido específico e pode revogá-lo", async () => {
  const request = { id: "request-a", event_id: "event-a", status: "REQUESTED", reason: "Reprocessamento autorizado", expires_at: "2126-01-01T00:00:00Z" };
  vi.mocked(api.get).mockResolvedValue({ data: [request] });
  vi.mocked(api.post).mockImplementation(async () => { vi.mocked(api.get).mockResolvedValue({ data: [{ ...request, status: "APPROVED" }] }); return { data: { status: "APPROVED" } }; });
  render(<SupportApprovalsPanel />);
  fireEvent.click(await screen.findByRole("button", { name: "Autorizar este reprocessamento" }));
  await waitFor(() => expect(api.post).toHaveBeenCalledWith("/support-authorizations/request-a/decision", { approve: true }));
  expect(await screen.findByRole("status")).toHaveTextContent("autorizado");
  fireEvent.click(screen.getByRole("button", { name: "Recusar / revogar" }));
  await waitFor(() => expect(api.post).toHaveBeenCalledWith("/support-authorizations/request-a/decision", { approve: false }));
});
