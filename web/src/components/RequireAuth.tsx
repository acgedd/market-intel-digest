import type { ReactNode } from "react";
import { Navigate, useLocation } from "react-router";
import { useAuth } from "../lib/auth";
import { loginPath } from "../lib/nextPath";
import { ErrorState, FullPageMessage } from "./StateViews";

/** Pages that need login. Not logged in: go to /login and remember this page. */
export default function RequireAuth({ children }: { children: ReactNode }) {
  const auth = useAuth();
  const location = useLocation();
  if (auth.status === "checking") {
    return (
      <FullPageMessage>
        <p role="status" className="text-slate-600">載入中…</p>
      </FullPageMessage>
    );
  }
  if (auth.status === "error") {
    return (
      <FullPageMessage>
        <div className="w-full max-w-md">
          <ErrorState
            message={`${auth.error ?? "連不到後端"}（本機請用桌面的「1 啟動後端.bat」）`}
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
