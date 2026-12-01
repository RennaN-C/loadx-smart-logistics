import { useState } from "react";
import { Navigate } from "react-router-dom";

import { Icon } from "../../../components/Icon";
import { useAuth } from "../hooks/useAuth";
import { SessionLoading } from "../components/SessionLoading";
import { BrandPanel } from "../components/BrandPanel";
import type { Role } from "../types";
import "./LoginPage.css";
import "./OrganizationSelectionPage.css";

const ROLE_LABELS: Record<Role, string> = {
  ADMIN: "Administrador",
  LOGISTICS_MANAGER: "Gestor de logística",
  CHECKER: "Conferente",
  DRIVER: "Motorista",
  CUSTOM: "Perfil personalizado",
};

function initials(name: string): string {
  const words = name.trim().split(/\s+/).filter(Boolean);
  if (words.length === 0) return "LX";
  if (words.length === 1) return Array.from(words[0]).slice(0, 2).join("").toUpperCase();
  return (Array.from(words[0])[0] + Array.from(words[words.length - 1])[0]).toUpperCase();
}

export function OrganizationSelectionPage() {
  const { status, organizations = [], activeOrganizationId, switchOrganization, logout } = useAuth();
  const [pendingId, setPendingId] = useState<string | null>(null);
  const [leaving, setLeaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const busy = pendingId !== null || leaving;

  if (status === "loading") return <SessionLoading />;
  if (status === "unauthenticated") return <Navigate to="/login" replace />;

  async function select(id: string) {
    if (busy || !switchOrganization) return;
    setPendingId(id);
    setError(null);
    try {
      await switchOrganization(id);
    } catch {
      setError("Não foi possível selecionar esta empresa. Verifique seu vínculo e tente novamente.");
      setPendingId(null);
    }
  }

  async function signOut() {
    if (busy) return;
    setLeaving(true);
    setError(null);
    try {
      await logout();
    } catch {
      setError("Não foi possível sair da conta. Tente novamente.");
      setLeaving(false);
    }
  }

  return (
    <div className="login-page organization-selection-page">
      <BrandPanel />
      <main className="login-formside">
        <section className="organization-picker" aria-labelledby="organization-title">
          <div className="organization-picker-top">
            <span className="organization-picker-mark" aria-hidden="true"><Icon name="home" size={24} /></span>
            <span className="organization-picker-kicker">LOADX · ORGANIZAÇÕES</span>
          </div>
          <header className="organization-picker-heading">
            <h2 id="organization-title">Selecione sua empresa</h2>
            <p>Escolha a operação que deseja acessar.</p>
          </header>
          {error ? <p className="organization-picker-error" role="alert">{error}</p> : null}
          {organizations.length === 0 ? (
            <p className="organization-picker-empty" role="alert">Nenhuma empresa disponível nesta sessão.</p>
          ) : (
            <>
              <p className="organization-picker-count">{organizations.length === 1 ? "1 empresa disponível" : `${organizations.length} empresas disponíveis`}</p>
              <ul className="organization-picker-list" aria-busy={pendingId !== null}>
                {organizations.map((organization) => {
                  const current = organization.id === activeOrganizationId;
                  const pending = organization.id === pendingId;
                  return (
                    <li key={organization.id}>
                      <button type="button" className="organization-choice"
                        disabled={busy || !switchOrganization}
                        aria-current={current ? "true" : undefined}
                        onClick={() => void select(organization.id)}>
                        <span className="organization-choice-avatar" aria-hidden="true">{initials(organization.displayName)}</span>
                        <span className="organization-choice-info">
                          <span className="organization-choice-name">{organization.displayName}</span>
                          <span className="organization-choice-role">{ROLE_LABELS[organization.role]}</span>
                          {current ? <span className="organization-choice-current">Empresa atual</span> : null}
                          {pending ? <span className="organization-choice-progress">Acessando…</span> : null}
                        </span>
                        <span className="organization-choice-arrow" aria-hidden="true"><Icon name="arrow-right" size={20} /></span>
                      </button>
                    </li>
                  );
                })}
              </ul>
            </>
          )}
          {pendingId !== null ? <p className="organization-picker-announcement" role="status">Selecionando empresa, aguarde.</p> : null}
          <footer className="organization-picker-footer">
            <span>Seus acessos são definidos por empresa.</span>
            <button type="button" className="organization-picker-logout" disabled={busy} onClick={() => void signOut()}>
              <Icon name="logout" size={18} />
              {leaving ? "Saindo…" : "Sair da conta"}
            </button>
          </footer>
        </section>
      </main>
    </div>
  );
}
