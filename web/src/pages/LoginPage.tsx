import { useState, type FormEvent } from "react";
import { Navigate, useNavigate, useSearchParams } from "react-router";
import { ApiError, apiFetch } from "../lib/api";
import { useAuth } from "../lib/auth";
import { safeNext } from "../lib/nextPath";
import type { Me } from "../lib/types";

export const WRONG_LOGIN = "帳號或密碼錯誤";

function loginErrorMessage(err: unknown): string {
  if (!(err instanceof ApiError)) return "發生未預期的錯誤，請重新整理";
  if (err.status === 401) return WRONG_LOGIN;
  return err.message; // 429 (locked, from the backend), 503 (busy), 0 (backend not reachable), others
}

export default function LoginPage() {
  const auth = useAuth();
  const navigate = useNavigate();
  const [params] = useSearchParams();
  const next = safeNext(params.get("next"));
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  if (auth.status === "in") return <Navigate to={next} replace />;

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (busy) return;
    setBusy(true);
    setError(null);
    try {
      await apiFetch<void>("/api/auth/login", { json: { username, password }, skipAuthRedirect: true });
      const me = await apiFetch<Me>("/api/auth/me", { skipAuthRedirect: true });
      auth.loggedIn(me);
      navigate(next, { replace: true });
    } catch (err) {
      setError(loginErrorMessage(err));
      if (err instanceof ApiError && err.status === 401) setPassword("");
      setBusy(false);
    }
  }

  return (
    <main className="flex min-h-screen items-center justify-center p-6">
      <form onSubmit={submit} className="w-full max-w-sm rounded-lg border border-slate-200 bg-white p-6 shadow-sm" noValidate>
        <h1 className="text-xl font-semibold">市場情資儀表板</h1>
        <p className="mt-1 text-sm text-slate-600">請登入</p>
        {auth.notice && (
          <p role="status" className="mt-4 rounded-md border border-amber-300 bg-amber-50 p-3 text-sm text-amber-900">
            {auth.notice}
          </p>
        )}
        {error && (
          <p role="alert" className="mt-4 rounded-md border border-red-300 bg-red-50 p-3 text-sm text-red-800">
            {error}
          </p>
        )}
        <label className="mt-4 block text-sm font-medium" htmlFor="username">帳號</label>
        <input
          id="username"
          name="username"
          autoComplete="username"
          value={username}
          onChange={(e) => setUsername(e.target.value)}
          required
          className="mt-1 w-full rounded-md border border-slate-300 px-3 py-2 focus:outline-none focus-visible:ring-2 focus-visible:ring-sky-500"
        />
        <label className="mt-3 block text-sm font-medium" htmlFor="password">密碼</label>
        <input
          id="password"
          name="password"
          type="password"
          autoComplete="current-password"
          value={password}
          onChange={(e) => setPassword(e.target.value)}
          required
          className="mt-1 w-full rounded-md border border-slate-300 px-3 py-2 focus:outline-none focus-visible:ring-2 focus-visible:ring-sky-500"
        />
        <button
          type="submit"
          disabled={busy || !username || !password}
          className="mt-5 w-full rounded-md bg-sky-700 px-3 py-2 font-medium text-white hover:bg-sky-800 focus:outline-none focus-visible:ring-2 focus-visible:ring-sky-500 disabled:cursor-not-allowed disabled:bg-slate-400"
        >
          {busy ? "登入中…" : "登入"}
        </button>
      </form>
    </main>
  );
}
