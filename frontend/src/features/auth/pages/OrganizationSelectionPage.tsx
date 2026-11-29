import { useState } from "react";
import { Navigate } from "react-router-dom";

import { useAuth } from "../hooks/useAuth";
import { SessionLoading } from "../components/SessionLoading";
import { BrandPanel } from "../components/BrandPanel";
import "./LoginPage.css";

export function OrganizationSelectionPage() {
  const { status, organizations = [], activeOrganizationId, switchOrganization } = useAuth();
  const [pendingId, setPendingId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  if (status === "loading") return <SessionLoading />;
  if (status === "unauthenticated") return <Navigate to="/login" replace />;
  if (organizations.length === 0) return <p role="alert">Nenhuma empresa disponível nesta sessão.</p>;

  async function select(id: string) {
    setPendingId(id);
    setError(null);
    try {
      await switchOrganization?.(id);
    } catch {
      setError("Não foi possível selecionar esta empresa. Verifique seu vínculo e tente novamente.");
      setPendingId(null);
    }
  }

  return (
    <div className="login-page">
      <BrandPanel />
      <main className="login-formside">
        <section className="login-card" aria-labelledby="organization-title">
          <h1 id="organization-title">Selecione sua empresa</h1>
          <p>Escolha a operação que deseja acessar.</p>
          {error ? <p role="alert">{error}</p> : null}
          <div className="organization-options">
            {organizations.map((organization) => (
              <button key={organization.id} type="button" className="btn-primary"
                disabled={pendingId !== null}
                aria-current={organization.id === activeOrganizationId ? "true" : undefined}
                onClick={() => void select(organization.id)}>
                <span>{organization.displayName}</span>
                <small>{organization.role === "LOGISTICS_MANAGER" ? "Gestor de logística" : organization.role === "ADMIN" ? "Administrador" : organization.role === "CHECKER" ? "Conferente" : organization.role === "DRIVER" ? "Motorista" : "Perfil personalizado"}</small>
              </button>
            ))}
          </div>
        </section>
      </main>
    </div>
  );
}
