import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { useLocation, useNavigate } from "react-router";
import { ApiError, apiFetch, setUnauthorizedHandler } from "./api";
import { translate } from "./i18n";
import { loginPath } from "./nextPath";
import { useToasts } from "./toasts";
import type { Me } from "./types";

export type AuthStatus = "checking" | "in" | "out" | "error";

interface AuthState {
  status: AuthStatus;
  me: Me | null;
  error: string | null;
  /** Shown on the login page: expired session, or a logout the server may not have received. */
  notice: string | null;
  /** True right after the person pressed sign-out: go to plain /login, not /login?next=. */
  loggedOut?: boolean;
}

export interface AuthApi extends AuthState {
  check: () => Promise<void>;
  loggedIn: (me: Me) => void;
  logout: () => Promise<void>;
  /** Same as an API 401: forget the session and go to the login page, remembering this page. */
  expire: () => void;
}

const AuthContext = createContext<AuthApi | null>(null);

function messageOf(err: unknown): string {
  return err instanceof ApiError ? err.message : translate("common.unexpected_error");
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const navigate = useNavigate();
  const toasts = useToasts();
  const location = useLocation();
  const where = useRef(location);
  useEffect(() => {
    where.current = location;
  }, [location]);
  const [state, setState] = useState<AuthState>({ status: "checking", me: null, error: null, notice: null });

  const check = useCallback(async () => {
    setState((s) => ({ ...s, status: "checking", error: null }));
    try {
      const me = await apiFetch<Me>("/api/auth/me", { skipAuthRedirect: true });
      setState({ status: "in", me, error: null, notice: null });
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        setState((s) => ({ ...s, status: "out", me: null, error: null }));
      } else {
        setState((s) => ({ ...s, status: "error", error: messageOf(err) }));
      }
    }
  }, []);

  const expire = useCallback(() => {
    const loc = where.current;
    if (loc.pathname === "/login") return;
    setState({ status: "out", me: null, error: null, notice: translate("auth.expired") });
    navigate(loginPath(loc.pathname + loc.search), { replace: true });
  }, [navigate]);

  useEffect(() => {
    void check();
  }, [check]);

  useEffect(() => {
    setUnauthorizedHandler(expire);
    return () => setUnauthorizedHandler(null);
  }, [expire]);

  const loggedIn = useCallback((me: Me) => setState({ status: "in", me, error: null, notice: null }), []);

  const logout = useCallback(async () => {
    let notice: string | null = null;
    try {
      await apiFetch<void>("/api/auth/logout", { json: {}, skipAuthRedirect: true });
      toasts.success("signed_out");
    } catch (err) {
      console.error("[auth] logout failed", err);
      notice = translate("auth.logout_failed");
    }
    // RequireAuth sends a logged-out person to plain /login (no ?next=), see `loggedOut`.
    setState({ status: "out", me: null, error: null, notice, loggedOut: true });
    navigate("/login", { replace: true });
  }, [navigate, toasts]);

  const value = useMemo<AuthApi>(
    () => ({ ...state, check, loggedIn, logout, expire }),
    [state, check, loggedIn, logout, expire],
  );
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthApi {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used inside AuthProvider");
  return ctx;
}
