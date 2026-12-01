import type { ReactNode } from "react";
import { Icon, type IconName } from "../../components/Icon";
import type { Dashboard } from "./api";

import { label } from "./platformFormat";

export function Status({ value }: { readonly value: string }) {
  return <span className="platform-status" data-status={value.toLowerCase()}>{label(value, "Sem classificação")}</span>;
}

export function Table({ title, headings, children }: {
  readonly title: string;
  readonly headings: readonly string[];
  readonly children: ReactNode;
}) {
  return <div className="platform-table-scroll" tabIndex={0} role="region" aria-label={title}>
    <table className="platform-table" aria-label={title}>
      <thead><tr>{headings.map((heading) => <th scope="col" key={heading}>{heading}</th>)}</tr></thead>
      <tbody>{children}</tbody>
    </table>
  </div>;
}

const metrics = [
  { key: "organizations", label: "Empresas", icon: "package" },
  { key: "memberships", label: "Vínculos de acesso", icon: "users" },
  { key: "registration_requests", label: "Solicitações de cadastro", icon: "orders" },
  { key: "queue", label: "Eventos da fila", icon: "planning" },
] as const satisfies readonly { key: keyof Dashboard; label: string; icon: IconName }[];

export function PlatformDashboard({ data }: { readonly data: Dashboard }) {
  return <>
    <div className="platform-grid">
      {metrics.map((item) => {
        const values = Object.entries(data[item.key]);
        return <section className="platform-card platform-metric" key={item.key}>
          <div className="platform-metric-icon"><Icon name={item.icon} size={23} /></div>
          <h2>{item.label}</h2>
          <strong className="platform-metric-total">{values.reduce((total, [, count]) => total + count, 0).toLocaleString("pt-BR")}</strong>
          {values.length > 0 ? <dl>{values.map(([status, count]) => <div key={status}><dt>{label(status)}</dt><dd>{count.toLocaleString("pt-BR")}</dd></div>)}</dl> : <p>Nenhum registro</p>}
        </section>;
      })}
    </div>
    <section className="platform-card platform-dashboard-mode">
      <div className="platform-metric-icon"><Icon name="gauge" size={24} /></div>
      <div><h2>Ambiente de testes</h2><p>{data.test_mode ? "A ativação temporária de empresas para testes está disponível." : "A ativação temporária de empresas para testes está desabilitada neste ambiente."}</p></div>
      <Status value={data.test_mode ? "active" : "disabled"} />
    </section>
  </>;
}
