import { useState } from "react";
import { Outlet } from "react-router";
import { useAuth } from "../lib/auth";
import { formatDateTime } from "../lib/format";
import { NoticeList, NoticeProvider } from "../lib/notices";
import Sidebar from "./Sidebar";

export default function Layout() {
  const auth = useAuth();
  const [menuOpen, setMenuOpen] = useState(true);
  const [loggingOut, setLoggingOut] = useState(false);
  return (
    <NoticeProvider>
      <div className="min-h-screen">
        <header className="sticky top-0 z-20 flex h-14 items-center gap-3 border-b border-slate-200 bg-white px-4">
          <button
            type="button"
            onClick={() => setMenuOpen((v) => !v)}
            aria-expanded={menuOpen}
            aria-controls="side-menu"
            className="rounded-md px-2 py-1 text-sm text-slate-600 hover:bg-slate-100 focus:outline-none focus-visible:ring-2 focus-visible:ring-sky-500"
          >
            {menuOpen ? "收合選單" : "展開選單"}
          </button>
          <span className="font-semibold">市場情資儀表板</span>
          <div className="ml-auto flex items-center gap-3 text-sm">
            {auth.me && (
              <span className="text-slate-600" title={`登入到期：${formatDateTime(auth.me.expires_at)}`}>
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
              className="rounded-md border border-slate-300 px-3 py-1 hover:bg-slate-100 focus:outline-none focus-visible:ring-2 focus-visible:ring-sky-500 disabled:text-slate-400"
            >
              {loggingOut ? "登出中…" : "登出"}
            </button>
          </div>
        </header>
        <div className="flex">
          {menuOpen && (
            <aside
              id="side-menu"
              className="sticky top-14 h-[calc(100vh-3.5rem)] w-52 shrink-0 border-r border-slate-200 bg-white"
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
