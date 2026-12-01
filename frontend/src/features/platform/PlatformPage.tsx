import { useCallback, useEffect, useState, type FormEvent, type ReactNode } from "react";
import { Link } from "react-router-dom";
import { Icon, type IconName } from "../../components/Icon";
import { Modal } from "../../components/Modal";
import { ApiError } from "../../types/api";
import { PlatformBrand } from "./PlatformIdentity";
import { PlatformLogin } from "./PlatformLogin";
import { PlatformDashboard, Status, Table } from "./PlatformPresentation";
import { date, diagnostic, label } from "./platformFormat";
import { platformApi as api, type Audit, type Dashboard, type Health, type Invitation, type IssuedLink, type Member, type Organization, type PlatformOwner, type QueueEvent, type Registration, type SupportRequest } from "./api";
import "./PlatformPage.css";

const tabs = {
  dashboard: { label: "Visão geral", description: "Acompanhe empresas, acessos e a atividade da plataforma.", icon: "home" },
  organizations: { label: "Empresas e acessos", description: "Gerencie empresas, vínculos de acesso e convites.", icon: "users" },
  registrations: { label: "Solicitações", description: "Analise as solicitações de cadastro já recebidas.", icon: "orders" },
  health: { label: "Saúde e integrações", description: "Consulte a disponibilidade dos serviços e integrações do LoadX.", icon: "gauge" },
  queue: { label: "Fila e suporte", description: "Acompanhe os eventos e solicite autorização à empresa para reprocessá-los.", icon: "planning" },
  audit: { label: "Auditoria", description: "Consulte o histórico de atividades administrativas.", icon: "report" },
  settings: { label: "Configurações", description: "Defina o endereço de contato da administração da plataforma.", icon: "settings" },
} satisfies Record<string, { label: string; description: string; icon: IconName }>;

type Tab = keyof typeof tabs;
const companyFields = [
  { key: "legal_name", label: "Razão social", required: true },
  { key: "display_name", label: "Nome de exibição", required: true },
  { key: "cnpj", label: "CNPJ" }, { key: "phone", label: "Telefone", type: "tel" },
  { key: "email", label: "E-mail de contato", type: "email" },
  { key: "logo_reference", label: "Endereço do logotipo (HTTPS)", type: "url", max: 2048 },
] as const satisfies readonly { key: keyof Organization; label: string; required?: boolean; type?: string; max?: number }[];

const inviteRoles = ["ADMIN", "LOGISTICS_MANAGER", "CHECKER"];
function formText(fields: FormData, key: string): string {
  const value = fields.get(key);
  return typeof value === "string" ? value.trim() : "";
}

function companyFieldMaxLength(field: (typeof companyFields)[number]): number {
  if ("max" in field) return field.max;
  switch (field.key) {
    case "email": return 255;
    case "phone": return 20;
    case "cnpj": return 18;
    default: return 160;
  }
}

function invitationStatus(item: Invitation, expired: boolean): string {
  if (item.accepted_at) return "Aceito";
  if (item.revoked_at) return "Revogado";
  return expired ? "Expirado" : "Aguardando aceite";
}

const errorText = (error: unknown) => error instanceof Error ? error.message : "Não foi possível concluir. Tente novamente.";

type Action = { title: string; run: (reason: string) => Promise<unknown> };

function Reason() {
  return <label>Justificativa<input name="reason" minLength={8} maxLength={255} required placeholder="Descreva o motivo da ação" /></label>;
}

function CellTitle({ title, detail }: { readonly title: string; readonly detail?: string | null }) {
  return <><strong>{title}</strong>{detail && <small>{detail}</small>}</>;
}

export function PlatformPage() {
  const [owner, setOwner] = useState<PlatformOwner | null>(null);
  const [checking, setChecking] = useState(true);
  const [sessionError, setSessionError] = useState("");
  const [tab, setTab] = useState<Tab>("dashboard");
  const [collapsed, setCollapsed] = useState(false);
  const [menuOpen, setMenuOpen] = useState(false);

  useEffect(() => {
    const controller = new AbortController();
    void api.get<PlatformOwner>("/me", controller.signal)
      .then((user) => { if (!controller.signal.aborted) setOwner(user); })
      .catch((error_: unknown) => {
        if (!controller.signal.aborted && !(error_ instanceof ApiError && error_.status === 401)) setSessionError(errorText(error_));
      })
      .finally(() => { if (!controller.signal.aborted) setChecking(false); });
    return () => controller.abort();
  }, []);

  const signedOut = useCallback(() => {
    setOwner(null); setTab("dashboard"); setSessionError(""); setMenuOpen(false);
  }, []);
  if (!owner) return <PlatformLogin onLogin={setOwner} checking={checking} sessionError={sessionError} />;

  return <div className={`platform-ui platform-shell ${collapsed ? "platform-collapsed" : ""} ${menuOpen ? "platform-menu-open" : ""}`}>
    <aside className="platform-sidebar">
      <PlatformBrand />
      <nav aria-label="Administração da plataforma" id="platform-navigation">
        {(Object.keys(tabs) as Tab[]).map((key) => <button key={key} type="button" title={tabs[key].label}
          aria-label={tabs[key].label} aria-current={key === tab ? "page" : undefined} onClick={() => { setTab(key); setMenuOpen(false); }}>
          <Icon name={tabs[key].icon} size={20} /><span>{tabs[key].label}</span>
        </button>)}
      </nav>
      <Link className="platform-operation" to="/" title="Operação da empresa" aria-label="Operação da empresa">
        <Icon name="truck" size={20} /><span>Operação da empresa</span>
      </Link>
    </aside>
    <div className="platform-workspace">
      <header className="platform-topbar">
        <button className="platform-desktop-menu" type="button" aria-controls="platform-navigation" aria-expanded={!collapsed}
          aria-label={collapsed ? "Expandir menu" : "Recolher menu"} onClick={() => setCollapsed(!collapsed)}><span className="platform-menu-icon" aria-hidden="true" /></button>
        <button className="platform-mobile-menu" type="button" aria-controls="platform-navigation" aria-expanded={menuOpen}
          aria-label={menuOpen ? "Fechar menu" : "Abrir menu"} onClick={() => setMenuOpen(!menuOpen)}><span className="platform-menu-icon" aria-hidden="true" /></button>
        <span className="platform-breadcrumb">Administração <span aria-hidden="true">/</span> <strong>{tabs[tab].label}</strong></span>
        <span className="platform-user"><span aria-hidden="true">{owner.name.slice(0, 1).toUpperCase()}</span><strong>{owner.name}</strong></span>
        <Logout onLogout={signedOut} />
      </header>
      <main className="platform-content">
        <header className={`platform-heading ${tab === "dashboard" ? "platform-hero" : ""}`}>
          <div><h1>{tab === "dashboard" ? "Painel da plataforma" : tabs[tab].label}</h1><p>{tabs[tab].description}</p></div>
        </header>
        <PlatformSection key={tab} tab={tab} onExpired={signedOut} />
      </main>
    </div>
  </div>;
}

function Logout({ onLogout }: { readonly onLogout: () => void }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  async function logout() {
    setBusy(true);
    setError("");
    try { await api.logout(); onLogout(); }
    catch (error_) {
      if (error_ instanceof ApiError && error_.status === 401) onLogout();
      else setError(errorText(error_));
    } finally { setBusy(false); }
  }
  return <div className="platform-logout">
    <button type="button" disabled={busy} onClick={() => { void logout(); }} title="Sair" aria-label="Sair"><Icon name="logout" size={20} /></button>
    {error && <p className="platform-alert" role="alert">{error}</p>}
  </div>;
}

function PlatformSection({ tab, onExpired }: { readonly tab: Tab; readonly onExpired: () => void }) {
  const [offset, setOffset] = useState(0);
  const [revision, setRevision] = useState(0);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [dashboard, setDashboard] = useState<Dashboard | null>(null);
  const [organizations, setOrganizations] = useState<Organization[]>([]);
  const [registrations, setRegistrations] = useState<Registration[]>([]);
  const [health, setHealth] = useState<Health | null>(null);
  const [queue, setQueue] = useState<QueueEvent[]>([]);
  const [support, setSupport] = useState<SupportRequest[]>([]);
  const [audit, setAudit] = useState<Audit[]>([]);
  const [supportContact, setSupportContact] = useState("");
  const [action, setAction] = useState<Action | null>(null);
  const [company, setCompany] = useState<Organization | "new" | null>(null);
  const [selected, setSelected] = useState<Organization | null>(null);
  const [link, setLink] = useState("");
  const [query, setQuery] = useState("");
  const [status, setStatus] = useState("");
  const reload = () => setRevision((value) => value + 1);

  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    async function load() {
      setLoading(true);
      setLoadError("");
      try {
        switch (tab) {
          case "dashboard": await api.get<Dashboard>("/dashboard", signal).then((data) => { if (!signal.aborted) setDashboard(data); }); break;
          case "organizations": await api.get<Organization[]>(`/organizations?offset=${offset}`, signal).then((data) => { if (!signal.aborted) setOrganizations(data); }); break;
          case "registrations": await api.get<Registration[]>("/registrations", signal).then((data) => { if (!signal.aborted) setRegistrations(data); }); break;
          case "audit": await api.get<Audit[]>(`/audit?offset=${offset}`, signal).then((data) => { if (!signal.aborted) setAudit(data); }); break;
          case "health": await api.get<Health>("/health", signal).then((data) => { if (!signal.aborted) setHealth(data); }); break;
          case "queue": {
            const [events, approvals] = await Promise.all([api.get<QueueEvent[]>(`/queue?offset=${offset}`, signal), api.get<SupportRequest[]>("/support-requests", signal)]);
            if (!signal.aborted) { setQueue(events); setSupport(approvals); }
            break;
          }
          case "settings": await api.get<Record<string, string>>("/settings", signal).then((data) => { if (!signal.aborted) setSupportContact(data.support_contact ?? ""); }); break;
        }
      } catch (error_) {
        if (!signal.aborted) {
          if (error_ instanceof ApiError && error_.status === 401) onExpired();
          else setLoadError(errorText(error_));
        }
      } finally {
        if (!signal.aborted) setLoading(false);
      }
    }
    void load();
    return () => controller.abort();
  }, [tab, offset, revision, onExpired]);

  async function act(operation: () => Promise<unknown>, close?: () => void, refresh = true) {
    if (busy) return;
    setBusy(true); setError(""); setNotice("");
    try {
      await operation();
      close?.();
      if (refresh) reload();
      setNotice("Alteração registrada.");
    } catch (error_) {
      if (error_ instanceof ApiError && error_.status === 401) onExpired();
      else setError(errorText(error_));
    } finally { setBusy(false); }
  }

  function reveal(issued: IssuedLink, kind: "invite" | "verify") {
    setSelected(null);
    const route = kind === "invite" ? "convite" : "verificar-contato";
    setLink(`${window.location.origin}/platform/${route}#${kind}=${encodeURIComponent(issued.token)}`);
  }

  function saveCompany(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const fields = new FormData(event.currentTarget);
    const payload = Object.fromEntries(companyFields.map(({ key }) => [key, formText(fields, key) || null]));
    void act(() => company && company !== "new" ? api.put(`/organizations/${company.id}`, payload) : api.post("/organizations", payload), () => setCompany(null));
  }

  const matches = (text: string) => text.toLocaleLowerCase("pt-BR").includes(query.trim().toLocaleLowerCase("pt-BR"));
  const visibleCompanies = organizations.filter((org) => (!status || org.status === status) && matches([org.display_name, org.legal_name, org.cnpj, org.email].join(" ")));
  const paginated = tab === "organizations" || tab === "audit" || tab === "queue";
  const counts: Partial<Record<typeof tab, number>> = { organizations: organizations.length, audit: audit.length, queue: queue.length };
  const count = counts[tab] ?? 0;
  const feedback = error && <p role="alert" className="platform-alert">{error}</p>;
  const closeDialog = (close: () => void) => { if (!busy) { setError(""); close(); } };

  return <div className="platform-section">
    {!company && !selected && !action && !link && feedback}
    {notice && !link && <output className="platform-success">{notice}</output>}
    {loading && <output className="platform-loading">Carregando dados…</output>}
    {loadError && <div className="platform-alert" role="alert">{loadError} <button type="button" onClick={reload}>Tentar novamente</button></div>}
    {!loading && !loadError && <>
      {tab === "dashboard" && dashboard && <PlatformDashboard data={dashboard} />}
      {tab === "organizations" && <>
        <div className="platform-toolbar">
          <label className="platform-search"><Icon name="search" size={18} /><input aria-label="Buscar empresa nesta página" placeholder="Buscar empresa nesta página" type="search" value={query} onChange={(e) => setQuery(e.target.value)} /></label>
          <select aria-label="Filtrar por situação" value={status} onChange={(e) => setStatus(e.target.value)}>
            <option value="">Todas as situações</option>
            {["ACTIVE", "PENDING", "SUSPENDED", "CANCELED"].map((value) => <option key={value} value={value}>{label(value)}</option>)}
          </select>
          <button type="button" className="platform-primary" onClick={() => setCompany("new")}><Icon name="plus" size={18} /> Cadastrar empresa</button>
        </div>
        {visibleCompanies.length ? <Table title="Empresas" headings={["Empresa", "Contato", "Situação", "Ações"]}>
          {visibleCompanies.map((org) => <tr key={org.id}>
            <td data-label="Empresa"><CellTitle title={org.display_name} detail={org.legal_name} />{org.cnpj && <small>{org.cnpj}</small>}</td>
            <td data-label="Contato"><CellTitle title={org.email ?? "—"} detail={org.phone} /></td>
            <td data-label="Situação"><Status value={org.status} />{org.test_only && <small>Testes até {date(org.test_access_expires_at)}</small>}</td>
            <td data-label="Ações"><div className="platform-actions">
              <button type="button" onClick={() => setSelected(org)}>Acessos e convites</button>
              <button type="button" aria-label={`Editar ${org.display_name}`} onClick={() => setCompany(org)}><Icon name="edit" size={17} /> Editar</button>
              {org.status !== "CANCELED" && <>
                <button type="button" onClick={() => setAction({ title: org.status === "ACTIVE" ? "Renovar período de testes" : "Ativar empresa por 7 dias de testes", run: (reason) => api.post(`/organizations/${org.id}/state`, { status: "ACTIVE", test_days: 7, reason }) })}>{org.status === "ACTIVE" ? "Renovar testes" : "Ativar testes"}</button>
                {org.status !== "SUSPENDED" && <button type="button" className="platform-danger" onClick={() => setAction({ title: `Suspender ${org.display_name}`, run: (reason) => api.post(`/organizations/${org.id}/state`, { status: "SUSPENDED", reason }) })}>Suspender</button>}
              </>}
            </div></td>
          </tr>)}
        </Table> : <p className="platform-empty">{query || status ? "Nenhuma empresa corresponde aos filtros desta página." : "Nenhuma empresa cadastrada nesta página."}</p>}
      </>}
      {tab === "registrations" && (registrations.length ? <Table title="Solicitações" headings={["Empresa", "Situação", "Contato confirmado em", "Ações"]}>
        {registrations.map((row) => <tr key={row.id}>
          <td><CellTitle title={row.display_name} detail={row.email} /></td><td><Status value={row.status} /></td><td>{date(row.verified_at)}</td>
          <td><div className="platform-actions">
            {row.status === "UNVERIFIED" && <button type="button" onClick={() => setAction({ title: "Gerar link de confirmação", run: async (reason) => reveal(await api.post<IssuedLink>(`/registrations/${row.id}/verification`, { reason }), "verify") })}>Gerar link de confirmação</button>}
            {row.status === "PENDING" && <button type="button" onClick={() => setAction({ title: "Aprovar cadastro e convidar administrador", run: async (reason) => {
              const result = await api.post<{ invitation: IssuedLink }>(`/registrations/${row.id}/decision?approve=true`, { reason });
              reveal(result.invitation, "invite");
            } })}>Aprovar e convidar</button>}
            {["UNVERIFIED", "PENDING"].includes(row.status) && <button type="button" className="platform-danger" onClick={() => setAction({ title: "Recusar solicitação", run: (reason) => api.post(`/registrations/${row.id}/decision?approve=false`, { reason }) })}>Recusar</button>}
          </div></td>
        </tr>)}
      </Table> : <p className="platform-empty">Nenhuma solicitação de cadastro.</p>)}
      {tab === "health" && health && <>
        <div className="platform-toolbar"><Status value={health.overall_status} /><span>Verificado em {date(health.checked_at)}</span><button type="button" onClick={reload}>Atualizar diagnóstico</button></div>
        <div className="platform-grid">{health.components.map((item) => <section key={item.component} className="platform-card">
          <h2>{label(item.component, item.component.replaceAll("_", " "))}</h2><Status value={item.status} /><p>{label(item.mode, "Modo não identificado")}</p>{diagnostic(item.reason_code) && <p>{diagnostic(item.reason_code)}</p>}
        </section>)}</div>
      </>}
      {tab === "queue" && <>
        {queue.length ? <Table title="Eventos de processamento" headings={["Evento / Empresa", "Situação", "Tentativas", "Ações"]}>
          {queue.map((event) => <tr key={event.id}><td><CellTitle title={event.id} detail={event.organization_id} /></td><td><Status value={event.status} /></td><td>{event.attempt_count}{event.last_error_code && <small>{diagnostic(event.last_error_code) ?? "Falha registrada"}</small>}</td>
            <td><button type="button" disabled={!["RETRYABLE", "TERMINAL", "UNCERTAIN"].includes(event.status)} onClick={() => setAction({ title: "Solicitar autorização por 30 minutos", run: (reason) => api.post("/support-requests", { organization_id: event.organization_id, event_id: event.id, reason, minutes: 30 }) })}>Solicitar autorização</button></td>
          </tr>)}
        </Table> : <p className="platform-empty">A fila está vazia nesta página.</p>}
        <h2>Autorizações de suporte</h2>
        {support.length ? <Table title="Autorizações de suporte" headings={["Motivo / Evento", "Situação", "Validade", "Ações"]}>
          {support.map((request) => <tr key={request.id}><td><CellTitle title={request.reason} detail={request.event_id} /><small>{request.target_organization_id}</small></td><td><Status value={request.status} /></td><td>{date(request.expires_at)}</td>
            <td><button type="button" disabled={busy || request.status !== "APPROVED" || new Date(request.expires_at) <= new Date()} onClick={() => { void act(() => api.post(`/support-requests/${request.id}/execute`)); }}>Reprocessar evento</button></td>
          </tr>)}
        </Table> : <p className="platform-empty">Nenhuma autorização solicitada.</p>}
      </>}
      {tab === "audit" && (audit.length ? <Table title="Histórico administrativo" headings={["Atividade", "Data e hora", "Responsável", "Empresa / Alvo"]}>
        {audit.map((event) => <tr key={event.id}>
          <td><CellTitle title={label(event.action, "Atividade administrativa")} detail={event.reason} /></td><td>{date(event.created_at)}</td>
          <td>{event.actor_id ?? "Contato externo"}</td><td><CellTitle title={event.target_organization_id ?? "Plataforma"} detail={event.target_id} /></td>
        </tr>)}
      </Table> : <p className="platform-empty">Nenhum evento administrativo nesta página.</p>)}
      {tab === "settings" && <section className="platform-card platform-settings">
        <h2>Contato de suporte</h2>
        <form className="platform-form" onSubmit={(event) => {
          event.preventDefault();
          const fields = new FormData(event.currentTarget);
          void act(() => api.put("/settings", { registration_open: false, support_contact: fields.get("support_contact"), reason: fields.get("reason") }));
        }}>
          <label>E-mail de suporte<input name="support_contact" type="email" required defaultValue={supportContact} /></label>
          <Reason /><button type="submit" disabled={busy} className="platform-primary">Salvar configurações</button>
        </form>
      </section>}
      {paginated && <nav className="platform-pagination" aria-label={`Paginação de ${tabs[tab].label}`}>
        <button type="button" disabled={!offset} onClick={() => setOffset(offset - 100)}>Anterior</button>
        <span>Página {offset / 100 + 1}</span>
        <button type="button" disabled={count < 100} onClick={() => setOffset(offset + 100)}>Próxima</button>
      </nav>}
    </>}
    {company && <Modal title={company === "new" ? "Cadastrar empresa" : "Editar empresa"} onClose={() => closeDialog(() => setCompany(null))}>
      <form className="platform-form" onSubmit={saveCompany}>
        {feedback}
        <div className="platform-field-grid">{companyFields.map((field) => <label key={field.key}>{field.label}
          <input name={field.key} type={"type" in field ? field.type : "text"} required={"required" in field}
            maxLength={companyFieldMaxLength(field)}
            defaultValue={company === "new" ? "" : company[field.key] ?? ""} />
        </label>)}</div>
        <DialogButtons busy={busy} submit="Salvar empresa" onClose={() => setCompany(null)} />
      </form>
    </Modal>}
    {selected && <OrganizationAccess key={selected.id} organization={selected} busy={busy} feedback={feedback}
      onClose={() => closeDialog(() => setSelected(null))} onIssue={(operation) => { void act(async () => reveal(await operation(), "invite"), undefined, false); }}
      onChange={(operation, complete) => { void act(operation, complete, false); }} />}
    {action && <Modal title={action.title} onClose={() => closeDialog(() => setAction(null))}>
      <form className="platform-form" onSubmit={(event) => {
        event.preventDefault();
        const reason = formText(new FormData(event.currentTarget), "reason");
        if (reason.length < 8) { setError("Informe uma justificativa de pelo menos 8 caracteres."); return; }
        void act(() => action.run(reason), () => setAction(null));
      }}>
        {feedback}<Reason /><DialogButtons busy={busy} submit="Confirmar" onClose={() => setAction(null)} />
      </form>
    </Modal>}
    {link && <Modal title="Link privado de uso único" subtitle="Envie o link ao destinatário por um canal privado." onClose={() => closeDialog(() => setLink(""))}>
      <div className="platform-form">
        {feedback}<label>Link de uso único<input readOnly value={link} onFocus={(e) => e.currentTarget.select()} /></label>
        <div className="platform-actions">
          <button type="button" className="platform-primary" onClick={() => {
            if (!navigator.clipboard) { setError("Selecione e copie o link manualmente."); return; }
            void navigator.clipboard.writeText(link).then(() => setNotice("Link copiado.")).catch(() => setError("Selecione e copie o link manualmente."));
          }}>Copiar link</button>
          <button type="button" onClick={() => setLink("")}>Ocultar link</button>
        </div>
        {notice === "Link copiado." && <output>Link copiado.</output>}
      </div>
    </Modal>}
  </div>;
}

function DialogButtons({ busy, submit, onClose }: { readonly busy: boolean; readonly submit: string; readonly onClose: () => void }) {
  return <div className="platform-actions platform-dialog-footer">
    <button type="button" disabled={busy} onClick={onClose}>Cancelar</button>
    <button type="submit" disabled={busy} className="platform-primary">{busy ? "Salvando…" : submit}</button>
  </div>;
}

function OrganizationAccess({ organization, busy, feedback, onClose, onIssue, onChange }: {
  readonly organization: Organization;
  readonly busy: boolean;
  readonly feedback: ReactNode;
  readonly onClose: () => void;
  readonly onIssue: (operation: () => Promise<IssuedLink>) => void;
  readonly onChange: (operation: () => Promise<unknown>, complete: () => void) => void;
}) {
  const [members, setMembers] = useState<Member[]>([]);
  const [invitations, setInvitations] = useState<Invitation[]>([]);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState("");
  const [revision, setRevision] = useState(0);
  const [reason, setReason] = useState("");
  const [reasonError, setReasonError] = useState("");
  const id = organization.id;
  const reload = useCallback(() => setRevision((value) => value + 1), []);

  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    setLoading(true);
    setLoadError("");
    void Promise.all([api.get<Member[]>(`/organizations/${id}/memberships`, signal), api.get<Invitation[]>(`/organizations/${id}/invitations`, signal)])
      .then(([currentMembers, currentInvitations]) => { if (!signal.aborted) { setMembers(currentMembers); setInvitations(currentInvitations); } })
      .catch((error_: unknown) => { if (!signal.aborted) setLoadError(errorText(error_)); })
      .finally(() => { if (!signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, [id, revision]);

  function change(operation: (value: string) => Promise<unknown>) {
    const value = reason.trim();
    if (value.length < 8) { setReasonError("Informe uma justificativa de pelo menos 8 caracteres."); return; }
    setReasonError("");
    onChange(() => operation(value), reload);
  }

  return <Modal title="Acessos e convites" subtitle={organization.display_name} onClose={onClose}>
    {feedback}
    {loadError && <div className="platform-alert" role="alert">{loadError} <button type="button" onClick={reload}>Tentar novamente</button></div>}
    <form className="platform-form" onSubmit={(event) => {
      event.preventDefault();
      const fields = new FormData(event.currentTarget);
      if (reason.trim().length < 8) { setReasonError("Informe uma justificativa de pelo menos 8 caracteres."); return; }
      setReasonError("");
      onIssue(() => api.post<IssuedLink>(`/organizations/${id}/invitations`, { email: fields.get("email"), role: fields.get("role"), reason: reason.trim() }));
    }}>
      <h3>Novo convite</h3>
      <div className="platform-field-grid">
        <label>E-mail do destinatário<input name="email" type="email" required maxLength={255} /></label>
        <label>Perfil de acesso<select name="role" defaultValue="ADMIN">{inviteRoles.map((role) => <option value={role} key={role}>{label(role)}</option>)}</select></label>
      </div>
      <label>Justificativa para convites e alterações<input minLength={8} maxLength={255} required value={reason} onChange={(e) => setReason(e.target.value)} /></label>
      {reasonError && <p role="alert" className="platform-alert">{reasonError}</p>}
      <button type="submit" className="platform-primary" disabled={busy || organization.status === "CANCELED"}>{busy ? "Salvando…" : "Emitir convite"}</button>
    </form>
    {loading && <output className="platform-loading">Carregando vínculos e convites…</output>}
    {!loading && !loadError && <>
      <h3>Vínculos de acesso</h3>
      {members.length ? <Table title="Vínculos de acesso" headings={["Pessoa", "Situação", "Perfil e ações"]}>
        {members.map((member) => {
          const update = (role: string, status: string) => change((value) => api.patch(`/organizations/${id}/memberships/${member.id}`, { role, status, reason: value }));
          return <tr key={member.id}><td><CellTitle title={member.name} detail={member.email} /></td><td><Status value={member.status} /></td><td><div className="platform-actions">
            <select aria-label={`Perfil de ${member.name}`} value={member.role} disabled={busy} onChange={(e) => update(e.target.value, member.status)}>
              {(inviteRoles.includes(member.role) ? inviteRoles : [...inviteRoles, member.role]).map((role) => <option value={role} key={role}>{label(role)}</option>)}
            </select>
            <button type="button" disabled={busy} onClick={() => update(member.role, member.status === "ACTIVE" ? "SUSPENDED" : "ACTIVE")}>{member.status === "ACTIVE" ? "Suspender" : "Reativar"}</button>
            <button type="button" className="platform-danger" disabled={busy || member.status === "REMOVED"} onClick={() => update(member.role, "REMOVED")}>Remover</button>
          </div></td></tr>;
        })}
      </Table> : <p className="platform-empty">Nenhum vínculo de acesso.</p>}
      <h3>Convites emitidos</h3>
      {invitations.length ? <Table title="Convites emitidos" headings={["Destinatário", "Situação", "Validade", "Ações"]}>
        {invitations.map((item) => {
          const expired = new Date(item.expires_at) <= new Date();
          return <tr key={item.id}><td><CellTitle title={item.email_normalized} detail={label(item.role)} /></td>
            <td>{invitationStatus(item, expired)}</td><td>{date(item.expires_at)}</td>
            <td>{!item.accepted_at && !item.revoked_at && !expired && <button type="button" className="platform-danger" disabled={busy} onClick={() => change((value) => api.post(`/invitations/${item.id}/revoke`, { reason: value }))}>Revogar</button>}</td>
          </tr>;
        })}
      </Table> : <p className="platform-empty">Nenhum convite emitido.</p>}
    </>}
    <div className="platform-dialog-footer"><button type="button" disabled={busy} onClick={onClose}>Fechar</button></div>
  </Modal>;
}
