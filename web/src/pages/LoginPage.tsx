import { useState, type FormEvent } from "react";
import { Navigate, useNavigate, useSearchParams } from "react-router";
import PageTitle from "../components/PageTitle";
import PixelFlowBackground from "../components/PixelFlowBackground";
import { ApiError, apiFetch } from "../lib/api";
import { useAuth } from "../lib/auth";
import { translate, useT } from "../lib/i18n";
import { safeNext } from "../lib/nextPath";
import { useToasts } from "../lib/toasts";
import type { Me } from "../lib/types";
import { ALERT_DANGER, ALERT_WARN, BTN_STRONG, CARD, INPUT } from "../lib/ui";

function loginErrorMessage(err: unknown): string {
  if (!(err instanceof ApiError)) return translate("common.unexpected_error");
  if (err.status === 401) return translate("auth.bad_credentials");
  return err.message; // 429 (locked, from the backend), 503 (busy), 0 (backend not reachable), others
}

export default function LoginPage() {
  const auth = useAuth();
  const t = useT();
  const navigate = useNavigate();
  const [params] = useSearchParams();
  const next = safeNext(params.get("next"));
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const toasts = useToasts();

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
      toasts.success("signed_in");
      navigate(next, { replace: true });
    } catch (err) {
      setError(loginErrorMessage(err));
      if (err instanceof ApiError && err.status === 401) setPassword("");
      setBusy(false);
    }
  }

  return (
    <main className="relative isolate flex min-h-screen items-center justify-center p-6">
      <PixelFlowBackground />
      <form onSubmit={submit} className={`${CARD} relative w-full max-w-sm`} noValidate>
        <PageTitle>{t("app.title")}</PageTitle>
        <p className="mt-1 text-sm text-fg-sub">{t("login.prompt")}</p>
        {auth.notice && (
          <p role="status" className={`${ALERT_WARN} mt-4`}>
            {auth.notice}
          </p>
        )}
        {error && (
          <p role="alert" className={`${ALERT_DANGER} mt-4`}>
            {error}
          </p>
        )}
        <label className="mt-4 block text-sm font-medium" htmlFor="username">{t("login.username")}</label>
        <input
          id="username"
          name="username"
          autoComplete="username"
          value={username}
          onChange={(e) => setUsername(e.target.value)}
          required
          className={`${INPUT} mt-1 w-full px-3 py-2`}
        />
        <label className="mt-3 block text-sm font-medium" htmlFor="password">{t("login.password")}</label>
        <input
          id="password"
          name="password"
          type="password"
          autoComplete="current-password"
          value={password}
          onChange={(e) => setPassword(e.target.value)}
          required
          className={`${INPUT} mt-1 w-full px-3 py-2`}
        />
        <button
          type="submit"
          disabled={busy || !username || !password}
          className={`${BTN_STRONG} mt-5 w-full px-3 py-2`}
        >
          {busy ? t("login.submitting") : t("login.submit")}
        </button>
      </form>
    </main>
  );
}
