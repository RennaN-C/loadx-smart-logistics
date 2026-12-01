import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { api } from "../../services/api";
import { CompanyInvitationsPanel } from "./CompanyInvitationsPanel";
import { SupportApprovalsPanel } from "./SupportApprovalsPanel";
vi.mock("../../services/api", () => ({ api: { get: vi.fn(), post: vi.fn() } }));
beforeEach(() => { vi.resetAllMocks(); vi.mocked(api.get).mockResolvedValue({ data: [] }); });

it("consulta e revoga convites da empresa sem oferecer emissão", async () => {
  vi.mocked(api.get).mockResolvedValue({ data: [{ id: "invite-a", email_normalized: "ficticio@example.test", role: "CHECKER", expires_at: "2126-01-01" }] });
  vi.mocked(api.post).mockResolvedValue({ data: {} });
  render(<CompanyInvitationsPanel />);
  const revoke = await screen.findByRole("button", { name: "Revogar convite de ficticio@example.test" });
  expect(screen.queryByRole("button", { name: /Emitir/ })).not.toBeInTheDocument();
  fireEvent.change(screen.getByLabelText("Justificativa para revogação"), { target: { value: "Revogação autorizada para testes" } });
  fireEvent.click(revoke);
  await waitFor(() => expect(api.post).toHaveBeenCalledWith("/organization-invitations/invite-a/revoke", { reason: "Revogação autorizada para testes" }));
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
