import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { useLocation, useNavigate } from "react-router";
import { ApiError, apiFetch, setUnauthorizedHandler } from "./api";
import { loginPath } from "./nextPath";
import type { Me } from "./types";

export const EXPIRED_NOTICE = "登入已過期，請重新登入";
export const LOGOUT_FAILED_NOTICE = "伺服器可能沒收到登出，請確認";

export type AuthStatus = "checking" | "in" | "out" | "error";

interface AuthState {
  status: AuthStatus;
  me: Me | null;
  error: string | null;
  /** Shown on the login page: expired session, or a logout the server may not have received. */
  notice: string | null;
  /** True right after the person pressed 登出: go to plain /login, not /login?next=. */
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
  return err instanceof ApiError ? err.message : "發生未預期的錯誤，請重新整理";
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const navigate = useNavigate();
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
    setState({ status: "out", me: null, error: null, notice: EXPIRED_NOTICE });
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
    } catch (err) {
      console.error("[auth] logout failed", err);
      notice = LOGOUT_FAILED_NOTICE;
    }
    // RequireAuth sends a logged-out person to plain /login (no ?next=), see `loggedOut`.
    setState({ status: "out", me: null, error: null, notice, loggedOut: true });
    navigate("/login", { replace: true });
  }, [navigate]);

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
