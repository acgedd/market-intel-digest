import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes, useLocation } from "react-router";
import { describe, expect, it } from "vitest";
import { zh } from "../lib/i18n/zh";
import { NAV_ITEMS } from "../nav";
import Sidebar from "./Sidebar";

function Where() {
  return <div data-testid="where">{useLocation().pathname}</div>;
}

function renderAt(path: string) {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <Sidebar />
      <Routes>
        <Route path="*" element={<Where />} />
      </Routes>
    </MemoryRouter>,
  );
}

describe("Sidebar", () => {
  it("lists exactly the five menu items in order, without 匯出", () => {
    expect(NAV_ITEMS.map((i) => zh[i.labelKey])).toEqual(["即時動態", "上傳", "挑選與歸類", "電子報", "設定"]);
  });

  it("U-39 every menu item is a link, 上傳 included; nothing is greyed out as 尚未開放", async () => {
    renderAt("/activity");
    expect(screen.getByRole("link", { name: "即時動態" })).toHaveAttribute("href", "/activity");
    expect(screen.queryByRole("link", { name: "最近的報告" })).toBeNull();
    expect(screen.getByRole("link", { name: "上傳" })).toHaveAttribute("href", "/upload");
    expect(screen.getByRole("link", { name: "挑選與歸類" })).toHaveAttribute("href", "/curate");
    expect(screen.getByRole("link", { name: "電子報" })).toHaveAttribute("href", "/newsletter");
    expect(screen.getByRole("link", { name: "設定" })).toHaveAttribute("href", "/settings");
    expect(screen.getAllByRole("link")).toHaveLength(5);
    expect(screen.queryByTestId("nav-disabled-upload")).toBeNull();
    expect(screen.queryByText("尚未開放")).toBeNull();
    await userEvent.click(screen.getByRole("link", { name: "上傳" }));
    expect(screen.getByTestId("where")).toHaveTextContent("/upload");
  });

  it("the current page is marked only by the surface background: no side bar, no colour", () => {
    renderAt("/curate");
    const current = screen.getByRole("link", { name: "挑選與歸類" });
    expect(current).toHaveClass("bg-surface", "text-fg");
    expect(current.className).not.toMatch(/\bborder-l|\bborder\b|sky|sage|sand/);
    const other = screen.getByRole("link", { name: "設定" });
    expect(other).toHaveClass("text-fg-sub");
    expect(other).not.toHaveClass("bg-surface");
  });
});
