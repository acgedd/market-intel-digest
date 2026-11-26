export const DEFAULT_PAGE = "/activity";

/**
 * Where to go after login. Only same-site paths: starts with "/", not "//", no backslash,
 * no control characters, not the login page itself. Anything else goes to the default page,
 * so the login page cannot be used to send someone to another website.
 */
export function safeNext(raw: string | null | undefined): string {
  if (!raw) return DEFAULT_PAGE;
  if (!raw.startsWith("/") || raw.startsWith("//") || raw.includes("\\")) return DEFAULT_PAGE;
  for (const ch of raw) {
    const code = ch.charCodeAt(0);
    if (code < 0x20 || code === 0x7f) return DEFAULT_PAGE;
  }
  if (raw === "/login" || raw.startsWith("/login?") || raw.startsWith("/login/")) return DEFAULT_PAGE;
  return raw;
}

/** /login, remembering the page the person was on (not when it is the login page or not a safe path). */
export function loginPath(current: string): string {
  const next = safeNext(current);
  if (next === DEFAULT_PAGE && current !== DEFAULT_PAGE) return "/login";
  return `/login?next=${encodeURIComponent(next)}`;
}
