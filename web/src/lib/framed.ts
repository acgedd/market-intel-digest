/**
 * Is this page inside someone else's frame? (docs/features/csp_proxy.feature C-06 to C-08)
 *
 * The server's CSP says frame-ancestors 'none', but the public proxy replaces that header, and a <meta> CSP
 * cannot carry frame-ancestors. So the page checks for itself: framed means top is not this window.
 * A browser that will not let the page read `top` (it throws) is treated as framed too.
 */
export function isFramed(win: Window): boolean {
  try {
    return win.top !== win.self;
  } catch {
    return true;
  }
}
