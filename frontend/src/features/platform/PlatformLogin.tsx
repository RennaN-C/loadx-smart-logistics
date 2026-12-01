import { useState, type FormEvent } from "react";
import { Link } from "react-router-dom";
import { ApiError } from "../../types/api";
import { Icon } from "../../components/Icon";
import { platformApi as api, type PlatformOwner } from "./api";
import { PlatformIdentity } from "./PlatformIdentity";

export function PlatformLogin({ onLogin, checking, sessionError }: {
  readonly onLogin: (user: PlatformOwner) => void;
  readonly checking: boolean;
  readonly sessionError: string;
}) {
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function login(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy || checking) return;
    const form = event.currentTarget;
    const fields = new FormData(form);
    setError("");
    setBusy(true);
    try {
      const user = await api.post<PlatformOwner>("/session", {
        email: fields.get("email"),
        password: fields.get("password"),
        code: fields.get("code"),
      });
      form.reset();
      onLogin(user);
    } catch (error_) {
      if (error_ instanceof ApiError && error_.code === "AUTH_IDENTITY_UNAVAILABLE") {
        setError("A verificação em duas etapas está temporariamente indisponível.");
      } else {
        setError(error_ instanceof Error ? error_.message : "Não foi possível entrar. Tente novamente.");
      }
    } finally {
      setBusy(false);
    }
  }

  const readyLabel = checking ? "Verificando sessão…" : "Entrar no painel";
  return <PlatformIdentity>
    <h1>Administração LoadX</h1>
    <p>Acesse o painel com sua conta administrativa e um código de verificação.</p>
    <form className="platform-form" onSubmit={login} aria-busy={busy || checking}>
      {(error || sessionError) && <p className="platform-alert" role="alert">{error || sessionError}</p>}
      <label>E-mail<input name="email" type="email" autoComplete="username" maxLength={255} required /></label>
      <label>Senha<input name="password" type="password" autoComplete="current-password" maxLength={128} required /></label>
      <label>Código de verificação ou recuperação<input name="code" autoComplete="one-time-code" minLength={6} maxLength={128} required /></label>
      <button type="submit" className="platform-primary" disabled={busy || checking}>
        {busy ? "Entrando…" : readyLabel} <Icon name="arrow-right" size={17} />
      </button>
    </form>
    <Link className="platform-identity-link" to="/login">Ir para o acesso da empresa</Link>
  </PlatformIdentity>;
}
