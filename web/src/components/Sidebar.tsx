import { NavLink } from "react-router";
import { CHIP, FOCUS_RING } from "../lib/ui";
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
              `rounded-md px-3 py-2 text-sm font-medium transition-[background-color] duration-200 ${FOCUS_RING} ` +
              (isActive ? "bg-surface text-fg" : "text-fg-sub hover:bg-fg/5")
            }
          >
            {item.label}
          </NavLink>
        ) : (
          <span
            key={item.path}
            aria-disabled="true"
            data-testid={`nav-disabled-${item.path.slice(1)}`}
            className="flex cursor-not-allowed items-center justify-between rounded-md px-3 py-2 text-sm text-fg-sub"
          >
            {item.label}
            <span className={`rounded px-1.5 py-0.5 text-xs ${CHIP}`}>尚未開放</span>
          </span>
        ),
      )}
    </nav>
  );
}
