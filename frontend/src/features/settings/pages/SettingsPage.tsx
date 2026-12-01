import { CompanyInvitationsPanel } from "../../platform/CompanyInvitationsPanel";
import { SupportApprovalsPanel } from "../../platform/SupportApprovalsPanel";
import { AccessManagementPanel } from "../../users/components/AccessManagementPanel";
import { Link, Navigate, useLocation } from "react-router-dom";
import { Icon } from "../../../components/Icon";
import { activeSettingsSection, SETTINGS_SECTIONS } from "../settingsSections";
import { useAuth } from "../../auth/hooks/useAuth";
import { CompanyProfileForm } from "../components/CompanyProfileForm";
import { SettingsSection } from "../components/SettingsSection";
import "./SettingsPage.css";

export function SettingsPage() {
  const { user } = useAuth();
  const { hash } = useLocation();
  const activeId = activeSettingsSection(hash);
  const accessManagement = activeId === "settings-users";
  if (!user) return null;
  // Links antigos para preferências pessoais continuam utilizáveis, sem duplicar a tela administrativa.
  if (["#settings-preferences", "#settings-account", "#settings-logistics"].includes(hash)) {
    return <Navigate replace to="/account?tab=preferences" />;
  }

  return (
    <div className="entity-page settings-page">
      <header className="entity-header settings-header">
        <div>
          <p className="settings-eyebrow">Administração</p>
          <h1>{accessManagement ? "Gestão de usuários" : "Configurações"}</h1>
          <p className="entity-lede">
            {accessManagement ? "Gerencie usuários, perfis e permissões de acesso."
              : "Gerencie os dados e os usuários da sua empresa."}
          </p>
        </div>
        <span className="settings-access"><Icon name="settings" size={16} />Acesso administrativo</span>
      </header>
      <nav className="section-navigation" aria-label="Seções de Configurações">
        {SETTINGS_SECTIONS.map((section) =>
          <Link key={section.id} to={`/settings#${section.id}`} aria-current={activeId === section.id ? "location" : undefined}>
            {section.label}
          </Link>,
        )}
      </nav>
      <div className="settings-content">
        <SettingsSection id="settings-company" title="Dados da empresa"
          description="Identificação e contato institucionais da organização selecionada."
          hidden={activeId !== "settings-company"}>
          <CompanyProfileForm />
        </SettingsSection>
        <SettingsSection id="settings-users" title="Gestão de usuários" headingHidden hidden={!accessManagement}>
          {accessManagement ? <><AccessManagementPanel /><CompanyInvitationsPanel /></> : null}
        </SettingsSection>
        <SettingsSection id="settings-support" title="Autorizações de suporte" headingHidden hidden={activeId !== "settings-support"}>
          {activeId === "settings-support" ? <SupportApprovalsPanel /> : null}
        </SettingsSection>
      </div>
    </div>
  );
}
