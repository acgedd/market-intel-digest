import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes, useLocation } from "react-router";
import { describe, expect, it } from "vitest";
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
    expect(NAV_ITEMS.map((i) => i.label)).toEqual(["即時動態", "上傳", "挑選與歸類", "電子報", "設定"]);
  });

  it("open items are links; not-open items are not links and do nothing when clicked", async () => {
    renderAt("/activity");
    expect(screen.getByRole("link", { name: "即時動態" })).toHaveAttribute("href", "/activity");
    expect(screen.queryByRole("link", { name: "最近的報告" })).toBeNull();
    expect(screen.getByRole("link", { name: "挑選與歸類" })).toHaveAttribute("href", "/curate");
    expect(screen.getByRole("link", { name: "電子報" })).toHaveAttribute("href", "/newsletter");
    expect(screen.getByRole("link", { name: "設定" })).toHaveAttribute("href", "/settings");
    expect(screen.getAllByRole("link")).toHaveLength(4);
    expect(screen.queryByRole("link", { name: /上傳/ })).toBeNull();
    expect(screen.queryByTestId("nav-disabled-settings")).toBeNull();
    const upload = screen.getByTestId("nav-disabled-upload");
    expect(upload).toHaveAttribute("aria-disabled", "true");
    expect(upload).toHaveTextContent("尚未開放");
    await userEvent.click(upload);
    expect(screen.getByTestId("where")).toHaveTextContent("/activity");
  });
});
