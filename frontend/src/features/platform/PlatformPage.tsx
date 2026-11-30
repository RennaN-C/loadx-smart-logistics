import { useCallback, useEffect, useState, type FormEvent } from "react";
import { Link } from "react-router-dom";
import { BrandPanel } from "../auth/components/BrandPanel";
import { platformApi as api, type Audit, type Dashboard, type Health, type Invitation, type IssuedLink, type Member, type Organization, type PlatformOwner, type QueueEvent, type Registration, type SupportRequest } from "./api";
import "./PlatformPage.css";

type Tab = "dashboard" | "organizations" | "registrations" | "health" | "queue" | "audit" | "settings";
const TABS: { id: Tab; label: string }[] = [{ id: "dashboard", label: "Visão geral" }, { id: "organizations", label: "Empresas e acessos" }, { id: "registrations", label: "Solicitações" }, { id: "health", label: "Saúde e integrações" }, { id: "queue", label: "Fila e intervenções" }, { id: "audit", label: "Auditoria da plataforma" }, { id: "settings", label: "Configurações globais" }];
const initialCompany = { legal_name: "", display_name: "", cnpj: "", phone: "", email: "", logo_reference: "" };
function errorText(error: unknown): string { return error instanceof Error ? error.message : "Não foi possível concluir. Tente novamente."; }
function date(value: string | null): string { return value ? new Date(value).toLocaleString("pt-BR") : "—"; }

export function PlatformPage() {
  const [owner, setOwner] = useState<PlatformOwner | null>(null);
  const [checking, setChecking] = useState(true);
  const [tab, setTab] = useState<Tab>("dashboard");
  const [loading, setLoading] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [reason, setReason] = useState("");
  const [dashboard, setDashboard] = useState<Dashboard | null>(null);
  const [organizations, setOrganizations] = useState<Organization[]>([]);
  const [registrations, setRegistrations] = useState<Registration[]>([]);
  const [audit, setAudit] = useState<Audit[]>([]);
  const [health, setHealth] = useState<Health | null>(null);
  const [queue, setQueue] = useState<QueueEvent[]>([]);
  const [support, setSupport] = useState<SupportRequest[]>([]);
  const [supportContact, setSupportContact] = useState("");
  const [registrationOpen, setRegistrationOpen] = useState(false);
  const [selected, setSelected] = useState("");
  const [editing, setEditing] = useState("");
  const [company, setCompany] = useState(initialCompany);
  const [members, setMembers] = useState<Member[]>([]);
  const [invitations, setInvitations] = useState<Invitation[]>([]);
  const [inviteEmail, setInviteEmail] = useState("");
  const [inviteRole, setInviteRole] = useState("ADMIN");
  const [link, setLink] = useState("");
  const [offset, setOffset] = useState(0);

  useEffect(() => { let active = true; void api.get<PlatformOwner>("/me").then((user) => { if (active) setOwner(user); }).catch(() => undefined).finally(() => { if (active) setChecking(false); }); return () => { active = false; }; }, []);

  const refresh = useCallback(async (signal?: AbortSignal) => {
    setLoading(true);
    try {
      if (tab === "dashboard") setDashboard(await api.get<Dashboard>("/dashboard", signal));
      if (tab === "organizations") setOrganizations(await api.get<Organization[]>(`/organizations?offset=${offset}`, signal));
      if (tab === "registrations") setRegistrations(await api.get<Registration[]>("/registrations", signal));
      if (tab === "audit") setAudit(await api.get<Audit[]>(`/audit?offset=${offset}`, signal));
      if (tab === "health") setHealth(await api.get<Health>("/health", signal));
      if (tab === "queue") { const [events, approvals] = await Promise.all([api.get<QueueEvent[]>(`/queue?offset=${offset}`, signal), api.get<SupportRequest[]>("/support-requests", signal)]); setQueue(events); setSupport(approvals); }
      if (tab === "settings") { const values = await api.get<Record<string, string>>("/settings", signal); setSupportContact(values.support_contact ?? ""); setRegistrationOpen(values.registration_open === "true"); }
    } finally { setLoading(false); }
  }, [tab, offset]);
  useEffect(() => { if (!owner) return; const controller = new AbortController(); void refresh(controller.signal).catch((e: unknown) => { if (!controller.signal.aborted) setError(errorText(e)); }); return () => controller.abort(); }, [owner, refresh]);
  const refreshMembers = useCallback(async (signal?: AbortSignal) => { if (!selected) return; const [m, i] = await Promise.all([api.get<Member[]>(`/organizations/${selected}/memberships`, signal), api.get<Invitation[]>(`/organizations/${selected}/invitations`, signal)]); setMembers(m); setInvitations(i); }, [selected]);
  useEffect(() => { if (!selected) return; const controller = new AbortController(); void refreshMembers(controller.signal).catch((e: unknown) => { if (!controller.signal.aborted) setError(errorText(e)); }); return () => controller.abort(); }, [selected, refreshMembers]);

  const act = async (operation: () => Promise<unknown>, needsReason = true) => {
    if (needsReason && reason.trim().length < 8) { setError("Informe uma justificativa de pelo menos 8 caracteres."); return; }
    setBusy(true); setError(""); setNotice("");
    try { await operation(); await refresh(); await refreshMembers(); setNotice("Operação concluída e registrada."); }
    catch (e: unknown) { setError(errorText(e)); }
    finally { setBusy(false); }
  };
  const reveal = (issued: IssuedLink, kind: "invite" | "verify") => setLink(`${window.location.origin}/platform/onboarding#${kind}=${encodeURIComponent(issued.token)}`);
  const saveCompany = (event: FormEvent) => { event.preventDefault(); const payload = Object.fromEntries(Object.entries(company).map(([key, value]) => [key, value || null])); void act(async () => { if (editing) await api.put(`/organizations/${editing}`, payload); else await api.post("/organizations", payload); setCompany(initialCompany); setEditing(""); }, false); };

  if (checking) return <main className="shell" role="status">Verificando sessão global…</main>;
  if (!owner) return <PlatformLogin onLogin={setOwner} />;
  return <main className="platform-page entity-page">
    <header className="entity-header"><div><p className="settings-eyebrow">LoadX · Administração global</p><h1>Painel da plataforma</h1><p>{owner.name} · PLATFORM_OWNER</p></div><div className="platform-actions"><Link to="/">Acessar operação com membership</Link><button className="btn-secondary" disabled={busy} onClick={() => { void act(async () => { await api.logout(); setOwner(null); setLink(""); }, false); }}>Encerrar sessão global</button></div></header>
    <p className="platform-boundary">A autoridade global não concede leitura de pedidos, documentos ou payloads das empresas. Ativação manual disponível exclusivamente para homologação explícita e temporária.</p>
    <nav className="section-navigation" aria-label="Administração da plataforma">{TABS.map((item) => <button key={item.id} aria-current={tab === item.id ? "page" : undefined} onClick={() => { setTab(item.id); setOffset(0); setError(""); setLink(""); }}>{item.label}</button>)}</nav>
    {error && <p role="alert" className="entity-error">{error}</p>}{notice && <p role="status">{notice}</p>}
    {link && <section className="platform-link"><h2>Link seguro · exibido uma única vez</h2><p>Entregue somente ao contato verificado por canal privado. Não publique este link em logs ou issues.</p><label>Link de uso único<input readOnly value={link} /></label><button className="btn-secondary" onClick={() => { if (!navigator.clipboard) { setError("Selecione e copie o link manualmente."); return; } void navigator.clipboard.writeText(link).then(() => setNotice("Link copiado.")).catch(() => setError("Selecione e copie o link manualmente.")); }}>Copiar link</button><button className="btn-secondary" onClick={() => setLink("")}>Ocultar link</button></section>}
    {tab !== "dashboard" && tab !== "health" && tab !== "audit" && <label className="platform-reason">Justificativa não secreta para ações administrativas<input minLength={8} maxLength={255} value={reason} onChange={(e) => setReason(e.target.value)} placeholder="Descreva o motivo da intervenção" /></label>}
    {loading && <p role="status">Carregando dados reais…</p>}
    <div aria-busy={busy}>
      {tab === "dashboard" && dashboard && <><h2>Indicadores da plataforma</h2><p>Homologação manual: {dashboard.test_mode ? "habilitada por configuração explícita" : "desabilitada"}</p><div className="platform-grid">{(["organizations", "memberships", "registration_requests", "queue"] as const).map((key, index) => <section className="platform-card" key={key}><h3>{["Empresas", "Vínculos", "Solicitações", "Eventos da fila"][index]}</h3>{Object.entries(dashboard[key]).length ? <dl>{Object.entries(dashboard[key]).map(([status, count]) => <div key={status}><dt>{status}</dt><dd>{count}</dd></div>)}</dl> : <p>Nenhum registro.</p>}</section>)}</div></>}
      {tab === "organizations" && <><h2>Empresas</h2><form className="platform-form" onSubmit={saveCompany}><h3>{editing ? "Editar identificação" : "Cadastrar empresa pendente"}</h3>{Object.entries(company).map(([key, value]) => <label key={key}>{({ legal_name: "Razão social", display_name: "Nome de exibição", cnpj: "CNPJ", phone: "Telefone", email: "Contato", logo_reference: "Logo HTTPS" } as Record<string, string>)[key]}<input value={value} required={["legal_name", "display_name"].includes(key)} maxLength={key === "logo_reference" ? 2048 : 160} onChange={(e) => setCompany({ ...company, [key]: e.target.value })} /></label>)}<button className="btn-primary" disabled={busy}>Salvar empresa</button>{editing && <button type="button" className="btn-secondary" onClick={() => { setEditing(""); setCompany(initialCompany); }}>Cancelar edição</button>}</form>
        <div className="platform-list">{organizations.map((org) => <article className="platform-card" key={org.id}><h3>{org.display_name}</h3><p>{org.status} {org.test_only ? `· Testes até ${date(org.test_access_expires_at)}` : ""}</p><p className="platform-id">{org.id}</p><div className="platform-actions"><button disabled={busy} onClick={() => { setEditing(org.id); setCompany({ legal_name: org.legal_name, display_name: org.display_name, cnpj: org.cnpj ?? "", phone: org.phone ?? "", email: org.email ?? "", logo_reference: org.logo_reference ?? "" }); }}>Editar</button><button disabled={busy} onClick={() => { setSelected(org.id); setMembers([]); setInvitations([]); }}>Administradores e vínculos</button>{org.status !== "CANCELED" && <><button disabled={busy} onClick={() => { void act(() => api.post(`/organizations/${org.id}/state`, { status: "ACTIVE", test_days: 7, reason })); }}>{org.status === "SUSPENDED" ? "Reativar por 7 dias de testes" : "Aprovar / renovar 7 dias de testes"}</button><button disabled={busy || org.status === "SUSPENDED"} onClick={() => { void act(() => api.post(`/organizations/${org.id}/state`, { status: "SUSPENDED", reason })); }}>Suspender</button></>}</div></article>)}</div>{!loading && !organizations.length && <p>Nenhuma empresa cadastrada.</p>}
        {selected && <section className="platform-card"><h3>Vínculos e convites · {organizations.find((o) => o.id === selected)?.display_name}</h3><form className="platform-form" onSubmit={(e) => { e.preventDefault(); void act(async () => reveal(await api.post<IssuedLink>(`/organizations/${selected}/invitations`, { email: inviteEmail, role: inviteRole, reason }), "invite")); }}><label>Email do destinatário<input type="email" required value={inviteEmail} onChange={(e) => setInviteEmail(e.target.value)} /></label><label>Papel autorizado<select value={inviteRole} onChange={(e) => setInviteRole(e.target.value)}>{["ADMIN", "LOGISTICS_MANAGER", "CHECKER"].map((role) => <option key={role}>{role}</option>)}</select></label><button className="btn-primary" disabled={busy}>Emitir convite seguro</button></form>
          {members.map((member) => <div className="platform-row" key={member.id}><span>{member.name} · {member.email} · {member.role} · {member.status}</span><select aria-label={`Papel de ${member.name}`} value={member.role} disabled={busy} onChange={(e) => { void act(() => api.patch(`/organizations/${selected}/memberships/${member.id}`, { role: e.target.value, status: member.status, reason })); }}>{["ADMIN", "LOGISTICS_MANAGER", "CHECKER", ...(member.role === "DRIVER" || member.role === "CUSTOM" ? [member.role] : [])].map((role) => <option key={role}>{role}</option>)}</select><button disabled={busy} onClick={() => { void act(() => api.patch(`/organizations/${selected}/memberships/${member.id}`, { role: member.role, status: member.status === "ACTIVE" ? "SUSPENDED" : "ACTIVE", reason })); }}>{member.status === "ACTIVE" ? "Suspender vínculo" : "Reativar vínculo"}</button><button disabled={busy} onClick={() => { void act(() => api.patch(`/organizations/${selected}/memberships/${member.id}`, { role: member.role, status: "REMOVED", reason })); }}>Remover vínculo</button></div>)}
          {!members.length && <p>Sem vínculos. Convide o primeiro administrador; a empresa permanece pendente até o aceite e a ativação explícita.</p>}
          <h4>Convites</h4>{invitations.map((i) => <div className="platform-row" key={i.id}><span>{i.email_normalized} · {i.role} · {i.accepted_at ? "Aceito" : i.revoked_at ? "Revogado" : `Expira ${date(i.expires_at)}`}</span>{!i.accepted_at && !i.revoked_at && <button disabled={busy} onClick={() => { void act(() => api.post(`/invitations/${i.id}/revoke`, { reason })); }}>Revogar convite</button>}</div>)}
        </section>}</>}
      {tab === "registrations" && <><h2>Solicitações de cadastro</h2>{registrations.map((r) => <article className="platform-card" key={r.id}><h3>{r.display_name}</h3><p>{r.email} · {r.status} · Contato verificado: {date(r.verified_at)}</p><div className="platform-actions">{r.status === "UNVERIFIED" && <button disabled={busy} onClick={() => { void act(async () => reveal(await api.post<IssuedLink>(`/registrations/${r.id}/verification`, { reason }), "verify")); }}>Gerar verificação para entregar ao contato</button>}{r.status === "PENDING" && <button disabled={busy} onClick={() => { void act(async () => { const result = await api.post<{ invitation: IssuedLink }>(`/registrations/${r.id}/decision?approve=true`, { reason }); reveal(result.invitation, "invite"); }); }}>Aprovar cadastro e convidar administrador</button>}{["UNVERIFIED", "PENDING"].includes(r.status) && <button disabled={busy} onClick={() => { void act(() => api.post(`/registrations/${r.id}/decision?approve=false`, { reason })); }}>Rejeitar solicitação</button>}</div></article>)}{!loading && !registrations.length && <p>Nenhuma solicitação.</p>}<Link to="/platform/onboarding">Abrir solicitação pública</Link></>}
      {tab === "health" && <><h2>Saúde e integrações globais</h2>{health && <><p>{health.overall_status} · {date(health.checked_at)}</p><div className="platform-grid">{health.components.map((c) => <section key={c.component} className="platform-card"><h3>{c.component}</h3><p>{c.status} · {c.mode}</p><p>{c.reason_code}</p></section>)}</div></>}<button disabled={loading} onClick={() => { void refresh().catch((e: unknown) => setError(errorText(e))); }}>Atualizar diagnóstico somente leitura</button></>}
      {tab === "queue" && <><h2>Fila global · metadados técnicos</h2><p>Reprocessamento exige autorização específica de outro ADMIN da empresa. Payloads e documentos não são exibidos.</p>{queue.map((event) => <article className="platform-card" key={event.id}><p className="platform-id">{event.id} · Empresa {event.organization_id}</p><p>{event.status} · {event.attempt_count} tentativas · {event.last_error_code ?? "Sem código de erro"}</p><button disabled={busy || !["RETRYABLE", "TERMINAL", "UNCERTAIN"].includes(event.status)} onClick={() => { void act(() => api.post("/support-requests", { organization_id: event.organization_id, event_id: event.id, reason, minutes: 30 })); }}>Solicitar autorização por 30 minutos</button></article>)}{!loading && !queue.length && <p>A fila está vazia.</p>}<h3>Autorizações de suporte</h3>{support.map((request) => <div className="platform-card" key={request.id}><p>{request.status} · {request.reason} · Expira {date(request.expires_at)}</p><p className="platform-id">Empresa {request.target_organization_id} · Evento {request.event_id}</p><button disabled={busy || request.status !== "APPROVED" || new Date(request.expires_at) <= new Date()} onClick={() => { void act(() => api.post(`/support-requests/${request.id}/execute`), false); }}>Executar reprocessamento autorizado</button></div>)}</>}
      {tab === "audit" && <><h2>Auditoria administrativa global</h2>{audit.map((event) => <article className="platform-card" key={event.id}><strong>{event.action}</strong><p>{date(event.created_at)} · {event.reason}</p><p className="platform-id">Ator {event.actor_id ?? "Contato externo verificado"} · Alvo {event.target_id ?? "Plataforma"} · Empresa {event.target_organization_id ?? "Global"}</p></article>)}{!loading && !audit.length && <p>Nenhum evento administrativo.</p>}</>}
      {tab === "settings" && <form className="platform-form" onSubmit={(event) => { event.preventDefault(); void act(() => api.put("/settings", { registration_open: registrationOpen, support_contact: supportContact, reason })); }}><h2>Configurações exclusivas da plataforma</h2><label><input type="checkbox" checked={registrationOpen} onChange={(e) => setRegistrationOpen(e.target.checked)} />Aceitar solicitações públicas</label><label>Contato de suporte<input type="email" required value={supportContact} onChange={(e) => setSupportContact(e.target.value)} /></label><p>Chaves, provedores e modo de testes são definidos somente pelo ambiente seguro.</p><button className="btn-primary" disabled={busy}>Salvar configurações globais</button></form>}
      {["organizations", "audit", "queue"].includes(tab) && <nav className="platform-actions" aria-label="Paginação"><button disabled={!offset || loading} onClick={() => setOffset(Math.max(0, offset - 100))}>Anterior</button><span>Página {offset / 100 + 1}</span><button disabled={loading || (tab === "organizations" ? organizations.length : tab === "audit" ? audit.length : queue.length) < 100} onClick={() => setOffset(offset + 100)}>Próxima</button></nav>}
    </div>
  </main>;
}

function PlatformLogin({ onLogin }: { readonly onLogin: (user: PlatformOwner) => void }) {
  const [email, setEmail] = useState(""); const [password, setPassword] = useState(""); const [code, setCode] = useState(""); const [error, setError] = useState(""); const [busy, setBusy] = useState(false);
  return <div className="login-page"><BrandPanel /><main className="login-formside"><form className="platform-form" onSubmit={(event) => { event.preventDefault(); setBusy(true); setError(""); void api.post<PlatformOwner>("/session", { email, password, code }).then((user) => { setPassword(""); setCode(""); onLogin(user); }).catch((e: unknown) => setError(errorText(e))).finally(() => setBusy(false)); }}><h1>Administração LoadX</h1><p>Acesso exclusivo do proprietário global. MFA obrigatório em cada login.</p>{error && <p role="alert">{error}</p>}<label>Email da identidade existente<input type="email" autoComplete="username" required value={email} onChange={(e) => setEmail(e.target.value)} /></label><label>Senha<input type="password" autoComplete="current-password" required value={password} onChange={(e) => setPassword(e.target.value)} /></label><label>Código MFA ou de recuperação<input autoComplete="one-time-code" required value={code} onChange={(e) => setCode(e.target.value)} /></label><button className="btn-primary" disabled={busy}>{busy ? "Verificando…" : "Entrar no painel global"}</button><Link to="/login">Entrar na operação da empresa</Link><Link to="/platform/onboarding">Solicitar cadastro de empresa</Link></form></main></div>;
}
