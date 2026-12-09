import { AnimatePresence, useReducedMotion } from "motion/react";
import * as m from "motion/react-m";
import { useState } from "react";
import { Outlet, useLocation } from "react-router";
import { useAuth } from "../lib/auth";
import { formatDateTime } from "../lib/format";
import { PAGE_ENTER, SIDEBAR_MOTION, SIDEBAR_STILL, useStart } from "../lib/motion";
import { useT } from "../lib/i18n";
import { NoticeList, NoticeProvider } from "../lib/notices";
import { BTN, FOCUS_RING } from "../lib/ui";
import Sidebar from "./Sidebar";

export default function Layout() {
  const auth = useAuth();
  const t = useT();
  const { pathname } = useLocation();
  const pageStart = useStart(PAGE_ENTER.initial);
  const reduce = useReducedMotion();
  // On a phone the 13rem menu would leave about 120px for the page: start closed below 768px wide
  // (where matchMedia does not exist, for example in unit tests, it starts open).
  const [menuOpen, setMenuOpen] = useState(() => !window.matchMedia || window.matchMedia("(min-width: 768px)").matches);
  const [loggingOut, setLoggingOut] = useState(false);
  return (
    <NoticeProvider>
      <div className="min-h-screen">
        <header className="sticky top-0 z-20 flex h-14 items-center gap-3 border-b border-line bg-canvas px-4">
          <button
            type="button"
            onClick={() => setMenuOpen((v) => !v)}
            aria-expanded={menuOpen}
            aria-controls="side-menu"
            aria-label={menuOpen ? t("layout.menu_collapse") : t("layout.menu_expand")}
            title={menuOpen ? t("layout.menu_collapse") : t("layout.menu_expand")}
            className={`flex h-8 w-8 items-center justify-center rounded-md text-fg-sub transition-[background-color,color] duration-200 hover:bg-fg/5 hover:text-fg ${FOCUS_RING}`}
          >
            {/* Sidebar icon: a rounded panel with a line marking the menu column */}
            <svg aria-hidden="true" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
              <rect x="3.5" y="4.5" width="17" height="15" rx="3.5" />
              <path d="M9.5 4.5v15" />
            </svg>
          </button>
          <span className="font-semibold">{t("app.title")}</span>
          <div className="ml-auto flex items-center gap-3 text-sm">
            {auth.me && (
              <span className="text-fg-sub" title={t("layout.session_expires", { time: formatDateTime(auth.me.expires_at) })}>
                {auth.me.username}
              </span>
            )}
            <button
              type="button"
              disabled={loggingOut}
              onClick={() => {
                setLoggingOut(true);
                void auth.logout();
              }}
              className={`${BTN} px-3 py-1`}
            >
              {loggingOut ? t("layout.signing_out") : t("layout.sign_out")}
            </button>
          </div>
        </header>
        <div className="flex">
          {/* Opens and closes by width (SIDEBAR_MOTION); no motion on the first screen (initial={false}). */}
          <AnimatePresence initial={false}>
            {menuOpen && (
              <m.aside
                key="side-menu"
                id="side-menu"
                {...SIDEBAR_MOTION}
                transition={reduce ? SIDEBAR_STILL : SIDEBAR_MOTION.transition}
                className="sticky top-14 h-[calc(100vh-3.5rem)] shrink-0 overflow-hidden border-r border-line bg-canvas"
              >
                <div className="h-full w-52">
                  <Sidebar />
                </div>
              </m.aside>
            )}
          </AnimatePresence>
          <main className="min-w-0 flex-1 p-6">
            <NoticeList />
            {/* A new address fades the page in and lifts it 4px (motion.feature M-16). Enter only, no exit: the
                next page never waits for the last one. The search part is not in the key, so filters do not replay it. */}
            <m.div key={pathname} {...PAGE_ENTER} initial={pageStart}>
              <Outlet />
            </m.div>
          </main>
        </div>
      </div>
    </NoticeProvider>
  );
}
