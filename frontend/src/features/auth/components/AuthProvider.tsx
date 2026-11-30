import { useCallback, useEffect, useMemo, useState, type ReactNode } from "react";

import { setSessionInvalidatedHandler } from "../../../services/api";
import { clearCsrfToken } from "../../../services/csrfToken";
import { getCurrentUser, getOrganizations, login as loginRequest, logout as logoutRequest, switchOrganization as switchRequest } from "../api/authApi";
import type { AuthContextValue, AuthenticatedUser, AuthStatus, OrganizationOption } from "../types";
import type { MfaChallenge } from "../mfaTypes";
import { clearOrganizationBrowserState, forgetSelectedOrganization, rememberSelectedOrganization, wasOrganizationSelected } from "../organizationSwitch";
import { AuthContext } from "./AuthContext";

interface AuthState {
  status: AuthStatus;
  user: AuthenticatedUser | null;
  pendingMfa?: MfaChallenge;
  accountNotice?: "password-changed" | "session-revoked";
  organizations: readonly OrganizationOption[];
  activeOrganizationId: string | null;
  organizationSelectionRequired: boolean;
}

interface AuthProviderProps {
  readonly children: ReactNode;
}

export function AuthProvider({ children }: AuthProviderProps) {
  const [state, setState] = useState<AuthState>(() => ({
    status: "loading",
    user: null,
    organizations: [], activeOrganizationId: null, organizationSelectionRequired: false,
  }));

  useEffect(() => {
    let active = true;

    Promise.all([getCurrentUser(), getOrganizations()])
      .then(([user, context]) => {
        if (active) {
          setState({ status: "authenticated", user, organizations: context.organizations,
            activeOrganizationId: context.activeOrganizationId,
            organizationSelectionRequired: context.organizations.length > 1 && !wasOrganizationSelected(context.activeOrganizationId) });
        }
      })
      .catch(() => {
        clearCsrfToken();
        forgetSelectedOrganization();
        if (active) {
          setState({ status: "unauthenticated", user: null, organizations: [], activeOrganizationId: null, organizationSelectionRequired: false });
        }
      });

    return () => {
      active = false;
    };
  }, []);

  useEffect(() => {
    setSessionInvalidatedHandler(() => {
      clearCsrfToken();
      forgetSelectedOrganization();
      setState({ status: "unauthenticated", user: null, organizations: [], activeOrganizationId: null, organizationSelectionRequired: false });
    });

    return () => setSessionInvalidatedHandler(null);
  }, []);

  const login = useCallback(async (email: string, password: string) => {
    const user = await loginRequest(email, password);
    forgetSelectedOrganization();
    const context = await getOrganizations();
    setState({ status: "authenticated", user, organizations: context.organizations,
      activeOrganizationId: context.activeOrganizationId,
      organizationSelectionRequired: context.organizations.length > 1 });
  }, []);

  const logout = useCallback(async () => {
    await logoutRequest();
    forgetSelectedOrganization();
    clearCsrfToken();
    setState({ status: "unauthenticated", user: null, organizations: [], activeOrganizationId: null, organizationSelectionRequired: false });
  }, []);

  const updateUser = useCallback((user: AuthenticatedUser | null, accountNotice?: "password-changed" | "session-revoked") => {
    if (user === null) clearCsrfToken();
    if (user === null) {
      forgetSelectedOrganization();
      setState({ status: "unauthenticated", user: null, accountNotice, organizations: [], activeOrganizationId: null, organizationSelectionRequired: false });
      return;
    }
    // Revalidating context must preserve the mounted profile editor and its feedback.
    // An MFA completion stays unauthenticated until the context is resolved.
    setState((current) => current.status === "authenticated"
      ? { ...current, user }
      : { ...current, status: "loading", user: null });
    void getOrganizations().then((context) => {
      setState({ status: "authenticated", user, accountNotice,
        organizations: context.organizations, activeOrganizationId: context.activeOrganizationId,
        organizationSelectionRequired: context.organizations.length > 1 && !wasOrganizationSelected(context.activeOrganizationId) });
    }).catch(() => {
      clearCsrfToken();
      forgetSelectedOrganization();
      setState({ status: "unauthenticated", user: null, organizations: [], activeOrganizationId: null, organizationSelectionRequired: false });
    });
  }, []);

  const beginMfa = useCallback((pendingMfa: MfaChallenge | undefined) => {
    clearCsrfToken();
    forgetSelectedOrganization();
    setState({ status: "unauthenticated", user: null, pendingMfa, organizations: [], activeOrganizationId: null, organizationSelectionRequired: false });
  }, []);

  const switchOrganization = useCallback(async (organizationId: string) => {
    if (!state.organizations.some((organization) => organization.id === organizationId)) {
      throw new Error("Organização não disponível nesta sessão.");
    }
    const context = await switchRequest(organizationId);
    if (context.activeOrganizationId !== organizationId) {
      throw new Error("A empresa ativa não corresponde à seleção.");
    }
    clearOrganizationBrowserState();
    rememberSelectedOrganization(organizationId);
    window.location.replace("/");
  }, [state.organizations]);

  const value = useMemo<AuthContextValue>(
    () => ({
      status: state.status,
      user: state.user,
      login,
      logout,
      updateUser,
      accountNotice: state.accountNotice,
      pendingMfa: state.pendingMfa,
      beginMfa,
      organizations: state.organizations,
      activeOrganizationId: state.activeOrganizationId,
      organizationSelectionRequired: state.organizationSelectionRequired,
      switchOrganization,
    }),
    [state.status, state.user, state.accountNotice, state.pendingMfa, state.organizations, state.activeOrganizationId, state.organizationSelectionRequired, beginMfa, login, logout, updateUser, switchOrganization],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}
