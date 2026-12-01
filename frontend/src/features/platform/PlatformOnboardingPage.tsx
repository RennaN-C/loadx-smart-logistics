import { useEffect, useState, type FormEvent } from "react";
import { Link, useLocation, useNavigate } from "react-router-dom";
import { platformApi as api } from "./api";
import { PlatformIdentity } from "./PlatformIdentity";
import "./PlatformPage.css";

export function PlatformOnboardingPage({ verification = false }: { readonly verification?: boolean }) {
  const { hash, pathname, search } = useLocation();
  const navigate = useNavigate();
  const [link, setLink] = useState<{ token: string; verify: boolean } | null>(null);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (!hash && !search) return;
    const fragment = new URLSearchParams(hash.slice(1));
    const verify = verification || fragment.has("verify");
    const token = fragment.get(verify ? "verify" : "invite");
    setLink(token ? { token, verify } : null);
    setError("");
    setMessage("");
    navigate(pathname, { replace: true });
  }, [hash, pathname, search, navigate, verification]);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!link || busy) return;
    const form = event.currentTarget;
    const fields = new FormData(form);
    setBusy(true);
    setError("");
    try {
      const result = await api.post<{ message?: string }>(link.verify ? "/public/registrations/verify" : "/public/invitations/accept", {
        token: link.token,
        ...(!link.verify && {
          name: fields.get("name"),
          password: fields.get("password"),
          second_factor: fields.get("code") || null,
        }),
      });
      form.reset();
      setLink(null);
      setMessage(result.message ?? "Contato confirmado. Aguarde o retorno da administração.");
    } catch (error_) {
      setError(error_ instanceof Error ? error_.message : "Não foi possível concluir. Tente novamente.");
    } finally {
      setBusy(false);
    }
  }

  const verify = link?.verify ?? verification;
  const actionLabel = verify ? "Confirmar contato" : "Aceitar convite";
  return <PlatformIdentity>
    <h1>{verify ? "Confirmar contato" : "Convite LoadX"}</h1>
    {message && <output className="platform-success">{message}</output>}
    {!message && !link && <p>Abra o link privado enviado pela administração do LoadX. Se você precisar de um novo link, fale com quem enviou o convite.</p>}
    {link && <>
      <p>{verify ? "Confirme o endereço de contato associado à solicitação." : "Use sua conta LoadX ou defina a senha de uma nova conta para aceitar o convite."}</p>
      <form className="platform-form" onSubmit={submit} aria-busy={busy}>
        {error && <p className="platform-alert" role="alert">{error}</p>}
        {!verify && <>
          <label>Nome completo<input name="name" autoComplete="name" required minLength={2} maxLength={120} /></label>
          <label>Senha atual ou nova<input name="password" type="password" required minLength={12} maxLength={128} autoComplete="off" /></label>
          <label>Código de verificação ou recuperação <small>Preencha se sua conta já usa verificação em duas etapas.</small><input name="code" autoComplete="one-time-code" /></label>
        </>}
        <button type="submit" className="platform-primary" disabled={busy}>{busy ? "Confirmando…" : actionLabel}</button>
      </form>
    </>}
    <Link className="platform-identity-link" to="/login">Ir para o acesso da empresa</Link>
  </PlatformIdentity>;
}
