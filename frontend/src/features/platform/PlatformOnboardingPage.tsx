import { useEffect, useState } from "react";
import { Link, useLocation, useNavigate } from "react-router-dom";
import { platformApi as api } from "./api";
import "./PlatformPage.css";

export function PlatformOnboardingPage() {
  const location = useLocation();
  const navigate = useNavigate();
  const [mode, setMode] = useState(() => { const fragment = new URLSearchParams(window.location.hash.slice(1)); return fragment.has("invite") ? "invite" : fragment.has("verify") ? "verify" : "request"; });
  const [token, setToken] = useState(() => { const fragment = new URLSearchParams(window.location.hash.slice(1)); return fragment.get("invite") ?? fragment.get("verify") ?? ""; });
  const [name, setName] = useState(""); const [password, setPassword] = useState(""); const [code, setCode] = useState("");
  const [company, setCompany] = useState({ legal_name: "", display_name: "", email: "" });
  const [availability, setAvailability] = useState<{ registration_open: boolean; support_contact: string } | null>(null);
  useEffect(() => { if (mode !== "request") return; const controller = new AbortController(); void api.get<{ registration_open: boolean; support_contact: string }>("/public/status", controller.signal).then(setAvailability).catch(() => { if (!controller.signal.aborted) setError("Não foi possível consultar a disponibilidade do cadastro."); }); return () => controller.abort(); }, [mode]);
  const [message, setMessage] = useState(""); const [error, setError] = useState(""); const [busy, setBusy] = useState(false);
  useEffect(() => {
    const fragment = new URLSearchParams(location.hash.slice(1));
    const incoming = fragment.get("invite") ?? fragment.get("verify");
    if (!incoming) return;
    setToken(incoming); setMode(fragment.has("invite") ? "invite" : "verify"); setMessage(""); setError("");
    navigate({ pathname: location.pathname, search: "", hash: "" }, { replace: true });
    window.history.replaceState(window.history.state, "", location.pathname);
  }, [location.hash, location.pathname, navigate]);
  return <main className="platform-page"><h1>Cadastro e convites LoadX</h1><nav className="section-navigation" aria-label="Cadastro de empresas">{[["request", "Solicitar acesso"], ["invite", "Aceitar convite"], ["verify", "Verificar contato"]].map(([id, label]) => <button type="button" key={id} aria-current={mode === id ? "page" : undefined} onClick={() => { setMode(id); setError(""); setMessage(""); }}>{label}</button>)}</nav>
    <form className="platform-form" onSubmit={(event) => { event.preventDefault(); setError(""); setMessage(""); setBusy(true); const operation = mode === "request" ? api.post<{ message: string }>("/public/registrations", company) : mode === "verify" ? api.post<{ message?: string }>("/public/registrations/verify", { token }) : api.post<{ message: string }>("/public/invitations/accept", { token, name, password, second_factor: code || null }); void operation.then((result) => { setToken(""); setPassword(""); setCode(""); setMessage(result.message ?? "Contato verificado. Aguarde aprovação do cadastro."); }).catch((e: unknown) => setError(e instanceof Error ? e.message : "Não foi possível concluir.")).finally(() => setBusy(false)); }}>
      <h2>{mode === "request" ? "Solicitar cadastro de empresa" : mode === "invite" ? "Aceitar vínculo autorizado" : "Confirmar titularidade do contato"}</h2>
      {mode === "request" && <p>{availability ? availability.registration_open ? "Solicitações abertas para análise." : "Solicitações temporariamente fechadas." : "Consultando disponibilidade…"}{availability?.support_contact && <> · <a href={`mailto:${availability.support_contact}`}>Contato de suporte da plataforma</a></>}</p>}
      {error && <p role="alert">{error}</p>}{message && <output>{message}</output>}
      {mode === "request" ? Object.entries(company).map(([key, value]) => <label key={key}>{{ legal_name: "Razão social", display_name: "Nome da empresa", email: "Email de contato" }[key]}<input required type={key === "email" ? "email" : "text"} maxLength={key === "email" ? 255 : 160} value={value} onChange={(e) => setCompany({ ...company, [key]: e.target.value })} /></label>) : <label>Token recebido por canal privado<input type="password" required autoComplete="off" value={token} onChange={(e) => setToken(e.target.value)} /></label>}
      {mode === "invite" && <><p>Se você já possui conta, informe a senha atual e o MFA, quando habilitado. Sua identidade global será preservada. Para conta nova, escolha uma senha forte.</p><label>Nome para uma nova conta<input required maxLength={120} value={name} onChange={(e) => setName(e.target.value)} /></label><label>Senha atual ou nova<input required type="password" minLength={12} maxLength={128} autoComplete="off" value={password} onChange={(e) => setPassword(e.target.value)} /></label><label>MFA ou código de recuperação de conta existente<input autoComplete="one-time-code" value={code} onChange={(e) => setCode(e.target.value)} /></label></>}
      <button type="submit" className="btn-primary" disabled={busy || (mode === "request" && !availability?.registration_open)}>{busy ? "Processando…" : mode === "request" ? "Enviar solicitação" : mode === "invite" ? "Aceitar convite" : "Verificar contato"}</button>
    </form><p>O aceite não cria licença comercial. A operação depende da ativação explícita para testes e da autenticação normal com MFA.</p><Link to="/login">Ir para login da empresa</Link> · <Link to="/platform">Painel global</Link>
  </main>;
}
