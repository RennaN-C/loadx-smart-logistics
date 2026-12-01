import { useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";

import { AlertBanner } from "../../../components/AlertBanner";
import { api } from "../../../services/api";
import { useAuth } from "../../auth/hooks/useAuth";
import { hasPermission } from "../../auth/permissions";

interface OccurrenceDetail {
  id: string;
  trip_id: string;
  delivery_id: string | null;
  type: string;
  description: string;
  created_at: string;
}

const TYPE_LABELS: Record<string, string> = {
  DAMAGED_PRODUCT: "Produto avariado",
  CUSTOMER_ABSENT: "Cliente ausente",
  WRONG_ADDRESS: "Endereço incorreto",
  REFUSED_PRODUCT: "Produto recusado",
  MISSING_VOLUME: "Volume faltante",
  DELAY: "Atraso",
  VEHICLE_PROBLEM: "Problema no veículo",
  LOADING_PROBLEM: "Problema no carregamento",
};

export function OccurrenceDetailPage() {
  const { occurrenceId } = useParams<{ occurrenceId: string }>();
  const { user, activeOrganizationId } = useAuth();
  return <ScopedOccurrenceDetail key={JSON.stringify([user?.id, activeOrganizationId, occurrenceId])} occurrenceId={occurrenceId} />;
}

function ScopedOccurrenceDetail({ occurrenceId }: Readonly<{ occurrenceId?: string }>) {
  const { user } = useAuth();
  const allowed = hasPermission(user, "loadx.trips.own") ||
    (hasPermission(user, "loadx.trips.read") && hasPermission(user, "loadx.occurrences.read"));
  const [detail, setDetail] = useState<OccurrenceDetail | null>(null);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    if (!allowed || !occurrenceId) return;
    const controller = new AbortController();
    api.get<OccurrenceDetail>(`/occurrences/${encodeURIComponent(occurrenceId)}`, { signal: controller.signal })
      .then(({ data }) => { if (!controller.signal.aborted) setDetail(data); })
      .catch(() => { if (!controller.signal.aborted) setFailed(true); });
    return () => controller.abort();
  }, [allowed, occurrenceId]);

  return <div className="entity-page">
    <header className="entity-header"><div><h1>Ocorrência</h1><p className="entity-lede">Registro operacional da viagem.</p></div></header>
    {!allowed || failed || !occurrenceId ? <AlertBanner>Ocorrência indisponível ou sem permissão de acesso.</AlertBanner> :
      detail ? <section aria-label="Detalhes da ocorrência">
        <h2>{TYPE_LABELS[detail.type] ?? "Ocorrência operacional"}</h2>
        <p>{detail.description}</p>
        <p>Referência: #{detail.id.slice(0, 8)}</p>
        <p>Registrada em {new Date(detail.created_at).toLocaleString("pt-BR")}</p>
        <Link className="btn-secondary" to={`/trips/${detail.trip_id}`}>Abrir viagem</Link>
        {detail.delivery_id && (hasPermission(user, "loadx.deliveries.read") || hasPermission(user, "loadx.trips.own")) ? <Link className="btn-secondary" to={`/deliveries?delivery=${detail.delivery_id}`}>Abrir entrega</Link> : null}
      </section> : <p className="entity-state" role="status">Carregando ocorrência…</p>}
  </div>;
}
