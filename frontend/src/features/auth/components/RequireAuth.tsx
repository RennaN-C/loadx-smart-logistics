import { Navigate, Outlet, useLocation } from "react-router-dom";

import { useAuth } from "../hooks/useAuth";
import { SessionLoading } from "./SessionLoading";

export function RequireAuth() {
  const { status, organizationSelectionRequired } = useAuth();
  const location = useLocation();

  if (status === "loading") {
    return <SessionLoading />;
  }

  if (status === "unauthenticated") {
    return <Navigate to="/login" state={{ from: location }} replace />;
  }

  if (organizationSelectionRequired) {
    return <Navigate to="/select-organization" replace />;
  }

  return <Outlet />;
}
