import type { ReactNode } from "react";
import { Icon } from "../../components/Icon";

export function PlatformBrand() {
  return <div className="platform-brand">
    <img src="/branding/loadx-login-mark.svg" alt="" width="46" height="32" />
    <span>Load<strong>X</strong><small>ADMINISTRAÇÃO</small></span>
  </div>;
}

export function PlatformIdentity({ children }: { readonly children: ReactNode }) {
  return <main className="platform-ui platform-identity">
    <div className="platform-identity-inner">
      <PlatformBrand />
      <section className="platform-identity-card">{children}</section>
      <p className="platform-identity-footer"><Icon name="priority" size={16} /> Acesso protegido</p>
    </div>
  </main>;
}
