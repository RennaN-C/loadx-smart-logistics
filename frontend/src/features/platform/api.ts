import axios from "axios";
import { ApiError } from "../../types/api";
import { toApiError } from "../../services/api";

// Independent CSRF memory and cookie. A platform 401 never alters tenant state.
const client = axios.create({ baseURL: `${(import.meta.env.VITE_API_URL ?? "/api/v1").replace(/\/$/, "")}/platform`, withCredentials: true, timeout: 10000 });
let csrf: string | undefined;
client.interceptors.request.use((config) => {
  if (csrf && config.method && ["post", "put", "patch", "delete"].includes(config.method)) config.headers.set("X-CSRF-Token", csrf);
  return config;
});
client.interceptors.response.use((response) => {
  if (typeof response.headers["x-csrf-token"] === "string") csrf = response.headers["x-csrf-token"];
  return response;
}, (error: unknown) => {
  if (axios.isAxiosError(error) && ["ECONNABORTED", "ETIMEDOUT"].includes(error.code ?? "")) {
    return Promise.reject(new ApiError("PLATFORM_TIMEOUT", "O servidor demorou para responder. Tente novamente em instantes."));
  }
  return Promise.reject(toApiError(error));
});

export const platformApi = {
  get: async <T>(path: string, signal?: AbortSignal): Promise<T> => (await client.get<T>(path, { signal, ...(path === "/me" && { timeout: 5000 }) })).data,
  post: async <T>(path: string, data: unknown = {}): Promise<T> => (await client.post<T>(path, data, path === "/session" ? { timeout: 30000 } : undefined)).data,
  put: async <T>(path: string, data: unknown): Promise<T> => (await client.put<T>(path, data)).data,
  patch: async <T>(path: string, data: unknown): Promise<T> => (await client.patch<T>(path, data)).data,
  logout: async () => { await client.delete("/session"); csrf = undefined; },
};

export interface PlatformOwner { id: string; name: string; role: "PLATFORM_OWNER" }
export interface Organization { id: string; legal_name: string; display_name: string; status: string; cnpj: string | null; phone: string | null; email: string | null; logo_reference: string | null; test_only: boolean; test_access_expires_at: string | null }
export interface Member { id: string; user_id: string; name: string; email: string; role: string; status: string }
export interface Invitation { id: string; email_normalized: string; role: string; expires_at: string; accepted_at: string | null; revoked_at: string | null }
export interface Registration { id: string; legal_name: string; display_name: string; email: string; status: string; verified_at: string | null }
export interface Audit { id: string; actor_id: string | null; action: string; target_id: string | null; target_organization_id: string | null; reason: string; created_at: string }
export interface QueueEvent { id: string; organization_id: string; status: string; attempt_count: number; next_attempt_at: string; last_error_code: string | null }
export interface SupportRequest { id: string; target_organization_id: string; event_id: string; requested_by_user_id: string; approved_by_user_id: string | null; reason: string; status: string; expires_at: string }
export interface Health { overall_status: string; checked_at: string; components: { component: string; status: string; mode: string; reason_code: string }[] }
export interface Dashboard { organizations: Record<string, number>; memberships: Record<string, number>; registration_requests: Record<string, number>; queue: Record<string, number>; test_mode: boolean }
export interface IssuedLink { token: string; expires_at: string }
