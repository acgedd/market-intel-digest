import type { zh } from "./zh";

/** English texts. The type makes a missing or extra key a compile error. Terms follow docs/planning/i18n_plan.md section 4. */
export const en: Record<keyof typeof zh, string> = {
  // ---------- app, menu, header ----------
  "app.title": "Market Intelligence Dashboard",
  "nav.activity": "Live Activity",
  "nav.upload": "Upload",
  "nav.curate": "Review & Classify",
  "nav.newsletter": "Newsletter",
  "nav.settings": "Settings",
  "nav.main_menu": "Main menu",
  "nav.not_open_badge": "Coming soon",
  "nav.not_open_message": "This feature isn't available yet.",
  "layout.menu_collapse": "Collapse menu",
  "layout.menu_expand": "Expand menu",
  "layout.session_expires": "Session expires: {time}",
  "layout.sign_out": "Sign out",
  "layout.signing_out": "Signing out…",

  // ---------- login ----------
  "login.prompt": "Please sign in",
  "login.username": "Username",
  "login.password": "Password",
  "login.submit": "Sign in",
  "login.submitting": "Signing in…",

  // ---------- language switch ----------
  "lang.zh": "中文",
  "lang.en": "English",
  "settings.language": "Language",

  // ---------- shared ----------
  "common.loading": "Loading…",
  "common.retry": "Retry",
  "common.previous": "Previous",
  "common.next": "Next",
  "common.pagination": "Pagination",
  "common.close": "Close",
  "common.unexpected_error": "Something went wrong. Please refresh the page.",

  // ---------- fixed data values, shown translated (the data itself never changes) ----------
  "relevance.high": "High",
  "relevance.medium": "Medium",
  "relevance.low": "Low",
  "relevance.none": "Not relevant",
  "relevance.unscreened": "Not screened",
  "reader.sales": "Sales",
  "reader.rd": "R&D",
  "reader.pm": "PM",
  "reader.exec": "Executive",

  // ---------- status labels ----------
  "badge.needs_review": "Needs manual check",
  "badge.snippet_only": "Search snippet only",
  "badge.duplicate": "Near-duplicate",
  "badge.insufficient": "Insufficient content",
  "badge.excluded": "Excluded",
  "badge.pending": "Summary pending",
  "badge.eligible": "Newsletter-ready",
  "badge.internal_only": "Purchased report, internal use only",
  "badge.ai_low_relevance": "AI judged relevance low",

  // ---------- save failure notices (lib/notices.tsx) ----------
  "notice.region": "Save failure notices",
  "notice.older": "{n} older failure messages are not shown",
  "notice.failed": "Couldn't save report #{id}: {message}",
  "notice.unconfirmed": "Couldn't confirm whether report #{id} was saved: {message}",
  "notice.dismiss": "Dismiss the notice for report #{id}",

  // ---------- messages made by the browser side (lib/api.ts, timeout.ts, auth.tsx, activityStream.ts) ----------
  "error.cannot_reach": "Can't reach the server",
  "auth.local_backend_hint": " (Running on your own computer? Start the backend with the start-backend script on the desktop.)",
  "error.network": "Can't reach the server. Please check that the backend is running.",
  "error.busy": "The system is busy. Please try again later.",
  "error.not_found": "Not found.",
  "error.file_too_large": "The file is too large. The limit is 75 MB.",
  "error.server_unavailable": "The server isn't responding (HTTP {status}). Please check that the backend is running.",
  "error.bad_response": "The server's reply could not be read (HTTP {status}).",
  "error.timeout": "The server took too long to respond.",
  "auth.expired": "Your session has expired. Please sign in again.",
  "auth.logout_failed": "The server may not have received the sign-out. Please check.",
  "stream.error": "The live feed hit an error and it was logged. Please reconnect.",
  "stream.dropped_auto": "Connection lost. The browser is reconnecting…",
  "stream.dropped_checking": "Connection lost. Checking your sign-in…",
  "stream.retry_in": "Reconnect attempt {attempt} in {seconds} s",
  "stream.hint_too_many": ". If it keeps failing, there may be too many live connections (5 at most). Close your other tabs.",
  "stream.hint_backend_down": ". The backend may not be running.",

  // ---------- pages of the shell ----------
  "notfound.title": "Page not found",
  "notfound.hint": "The address may be mistyped.",
  "notfound.back": "Back to Live Activity",
  "framed.notice": "This page can't be embedded in other sites.",
  "framed.open": "Open this address in a new tab",

  // ---------- backend error codes (same keys as the codes the backend sends) ----------
  "auth.bad_credentials": "Incorrect username or password",
  "auth.not_logged_in": "Please sign in first",
  "auth.login_locked": "Too many failed sign-in attempts. Please try again in {minutes} minutes.",
  "request.bad_origin": "The request came from an unexpected origin and was rejected.",
  "request.missing_csrf": "A security header is missing. Please use the dashboard.",
  "request.json_only": "Only Content-Type: application/json is accepted.",
  "request.invalid": "Invalid request parameter.",
  "report.not_found": "Report not found.",
  "budget.monthly_exceeded": "AI spending this month is US${spent_usd}, which has reached the limit of US${limit_usd}. AI calls are stopped.",
  "settings.run_already_running": "A collection run is already in progress.",

  // ---------- round 2, page curate / detail / newsletter (worker B): add below this line ----------


  // ---------- round 2, page upload / settings / activity / steps (worker C): add below this line ----------
};
