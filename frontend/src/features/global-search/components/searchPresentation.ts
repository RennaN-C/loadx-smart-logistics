import type { IconName } from "../../../components/Icon";
import { hasPermission, type PermissionSubject } from "../../auth/permissions";
import type { SearchCategory, SearchResult } from "../api/searchApi";

export const CATEGORIES: Record<SearchCategory, { label: string; icon: IconName; path: string }> = {
  order: { label: "Pedidos", icon: "orders", path: "/orders?" },
  customer: { label: "Clientes", icon: "users", path: "/contacts?" },
  truck: { label: "Caminhões", icon: "truck", path: "/trucks?" },
  driver: { label: "Motoristas", icon: "users", path: "/contacts?" },
  trip: { label: "Viagens", icon: "truck", path: "/trips/" },
  product: { label: "Produtos", icon: "package", path: "/products?" },
  planning: { label: "Planejamentos", icon: "planning", path: "/planning/" },
  loading: { label: "Carregamentos", icon: "package", path: "/loading/" },
  delivery: { label: "Entregas", icon: "truck", path: "/deliveries?" },
  occurrence: { label: "Ocorrências", icon: "orders", path: "/occurrences/" },
};

const ALL_CATEGORIES = Object.keys(CATEGORIES);
const READ_PERMISSION: Record<SearchCategory, string> = {
  order: "loadx.orders.read",
  customer: "loadx.customers.read",
  truck: "loadx.trucks.read",
  driver: "loadx.drivers.read",
  trip: "loadx.trips.read",
  product: "loadx.products.read",
  planning: "loadx.planning.read",
  loading: "loadx.loading.read",
  delivery: "loadx.deliveries.read",
  occurrence: "loadx.occurrences.read",
};

/** Defesa de apresentação; não substitui o RBAC e o escopo de vínculo da API. */
export function visibleResults(items: SearchResult[], user: PermissionSubject) {
  return items.filter((item) => {
    const metadata = CATEGORIES[item.category];
    if (!metadata || !item.href.startsWith(metadata.path)) return false;
    if (["trip", "delivery", "occurrence"].includes(item.category) && hasPermission(user, "loadx.trips.own")) return true;
    if (item.category === "occurrence" && !hasPermission(user, "loadx.trips.read")) return false;
    return hasPermission(user, READ_PERMISSION[item.category]);
  })
    .sort((a, b) => ALL_CATEGORIES.indexOf(a.category) - ALL_CATEGORIES.indexOf(b.category));
}

/** Referência curta para exibição; o destino e a identidade permanecem completos. */
export function searchResultTitle(result: SearchResult): string {
  if (!["order", "trip", "planning", "loading", "delivery", "occurrence"].includes(result.category)) return result.title;
  return result.title.replace(/\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b/gi, (id) => `#${id.slice(0, 8)}`);
}
