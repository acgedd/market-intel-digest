import type { ReactNode } from "react";
import { Navigate, useLocation } from "react-router";
import { useAuth } from "../lib/auth";
import { useT } from "../lib/i18n";
import { loginPath } from "../lib/nextPath";
import { ErrorState, FullPageMessage } from "./StateViews";

/** Pages that need login. Not logged in: go to /login and remember this page. */
export default function RequireAuth({ children }: { children: ReactNode }) {
  const auth = useAuth();
  const t = useT();
  const location = useLocation();
  if (auth.status === "checking") {
    return (
      <FullPageMessage>
        <p role="status" className="text-fg-sub">{t("common.loading")}</p>
      </FullPageMessage>
    );
  }
  if (auth.status === "error") {
    return (
      <FullPageMessage>
        <div className="w-full max-w-md">
          <ErrorState
            message={`${auth.error ?? t("error.cannot_reach")}${t("auth.local_backend_hint")}`}
            onRetry={() => void auth.check()}
          />
        </div>
      </FullPageMessage>
    );
  }
  if (auth.status === "out") {
    const to = auth.loggedOut ? "/login" : loginPath(location.pathname + location.search);
    return <Navigate to={to} replace />;
  }
  return <>{children}</>;
}
