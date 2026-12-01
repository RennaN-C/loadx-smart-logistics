import { useCallback, useEffect, useState } from "react";
import { api } from "../../services/api";
import type { Invitation } from "./api";
import { date, label } from "./platformFormat";

function invitationStatus(row: Invitation): string {
  if (row.accepted_at) return "Aceito";
  if (row.revoked_at) return "Revogado";
  return `Expira em ${date(row.expires_at)}`;
}

export function CompanyInvitationsPanel() {
  const [rows, setRows] = useState<Invitation[]>([]);
  const [reason, setReason] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [loading, setLoading] = useState(true);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      setRows((await api.get<Invitation[]>("/organization-invitations")).data);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load().catch((error_: unknown) => setError(error_ instanceof Error ? error_.message : "Falha ao consultar convites."));
  }, [load]);

  async function revoke(id: string) {
    if (reason.trim().length < 8) {
      setError("Informe uma justificativa de pelo menos 8 caracteres.");
      return;
    }
    setBusy(true);
    setError("");
    try {
      await api.post(`/organization-invitations/${id}/revoke`, { reason: reason.trim() });
      await load();
    } catch (error_) {
      setError(error_ instanceof Error ? error_.message : "Falha ao revogar convite.");
    } finally {
      setBusy(false);
    }
  }

  return <section className="platform-card">
    <h2>Convites para esta empresa</h2>
    <p>Os convites são emitidos pela administração do LoadX. Consulte e revogue os convites desta empresa aqui.</p>
    {error && <p role="alert">{error}</p>}
    {loading && <output>Carregando convites…</output>}
    {rows.length > 0 && <div className="platform-form"><label>
      <span>Justificativa para revogação</span>
      <input minLength={8} maxLength={255} value={reason} onChange={(e) => setReason(e.target.value)} />
    </label></div>}
    {rows.map((row) => <div className="platform-row" key={row.id}>
      <span>{row.email_normalized} · {label(row.role)} · {invitationStatus(row)}</span>
      {!row.accepted_at && !row.revoked_at && <button type="button" disabled={busy} onClick={() => { void revoke(row.id); }}>
        Revogar convite de {row.email_normalized}
      </button>}
    </div>)}
    {!loading && !rows.length && !error && <p>Nenhum convite emitido nesta empresa.</p>}
  </section>;
}
