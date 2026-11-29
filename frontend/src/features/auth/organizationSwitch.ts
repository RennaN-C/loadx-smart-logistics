/** Remove pending request metadata before leaving the old organization. */
export function clearOrganizationBrowserState(): void {
  try {
    for (let index = sessionStorage.length - 1; index >= 0; index -= 1) {
      const key = sessionStorage.key(index);
      if (key?.startsWith("loadx:optimization-request:")) sessionStorage.removeItem(key);
    }
  } catch {
    // Browser storage is optional; the full navigation clears in-memory state.
  }
}

const SELECTED_ORGANIZATION_KEY = "loadx:selected-organization:v1";

export function rememberSelectedOrganization(organizationId: string): void {
  try { sessionStorage.setItem(SELECTED_ORGANIZATION_KEY, organizationId); } catch { /* Optional browser state. */ }
}

export function wasOrganizationSelected(organizationId: string): boolean {
  try { return sessionStorage.getItem(SELECTED_ORGANIZATION_KEY) === organizationId; } catch { return false; }
}

export function forgetSelectedOrganization(): void {
  try { sessionStorage.removeItem(SELECTED_ORGANIZATION_KEY); } catch { /* Optional browser state. */ }
}
