import { useState } from "react";
import { Outlet } from "react-router";
import { useAuth } from "../lib/auth";
import { formatDateTime } from "../lib/format";
import { NoticeList, NoticeProvider } from "../lib/notices";
import { BTN, FOCUS_RING } from "../lib/ui";
import Sidebar from "./Sidebar";

export default function Layout() {
  const auth = useAuth();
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
            className={`rounded-md px-2 py-1 text-sm text-fg-sub transition-[background-color] duration-200 hover:bg-fg/5 ${FOCUS_RING}`}
          >
            {menuOpen ? "收合選單" : "展開選單"}
          </button>
          <span className="font-semibold">市場情資儀表板</span>
          <div className="ml-auto flex items-center gap-3 text-sm">
            {auth.me && (
              <span className="text-fg-sub" title={`登入到期：${formatDateTime(auth.me.expires_at)}`}>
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
              {loggingOut ? "登出中…" : "登出"}
            </button>
          </div>
        </header>
        <div className="flex">
          {menuOpen && (
            <aside
              id="side-menu"
              className="sticky top-14 h-[calc(100vh-3.5rem)] w-52 shrink-0 border-r border-line bg-canvas"
            >
              <Sidebar />
            </aside>
          )}
          <main className="min-w-0 flex-1 p-6">
            <NoticeList />
            <Outlet />
          </main>
        </div>
      </div>
    </NoticeProvider>
  );
}
