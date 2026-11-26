import { NavLink } from "react-router";
import { NAV_ITEMS } from "../nav";

export default function Sidebar() {
  return (
    <nav aria-label="主選單" className="flex flex-col gap-1 p-3">
      {NAV_ITEMS.map((item) =>
        item.open ? (
          <NavLink
            key={item.path}
            to={item.path}
            className={({ isActive }) =>
              "rounded-md px-3 py-2 text-sm font-medium focus:outline-none focus-visible:ring-2 focus-visible:ring-sky-500 " +
              (isActive ? "bg-sky-100 text-sky-900" : "text-slate-700 hover:bg-slate-100")
            }
          >
            {item.label}
          </NavLink>
        ) : (
          <span
            key={item.path}
            aria-disabled="true"
            data-testid={`nav-disabled-${item.path.slice(1)}`}
            className="flex cursor-not-allowed items-center justify-between rounded-md px-3 py-2 text-sm text-slate-400"
          >
            {item.label}
            <span className="rounded bg-slate-100 px-1.5 py-0.5 text-xs text-slate-500">尚未開放</span>
          </span>
        ),
      )}
    </nav>
  );
}
