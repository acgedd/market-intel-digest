import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import type { SettingsBudget } from "../lib/types";
import { BudgetBanner, formatUsd } from "./BudgetBanner";

const BUDGET: SettingsBudget = { month_spent_usd: 10.5, monthly_limit_usd: 10, exceeded: true };

describe("BudgetBanner", () => {
  it("shows nothing while the budget is not used up", () => {
    render(<BudgetBanner budget={{ ...BUDGET, exceeded: false }} />);
    expect(screen.queryByTestId("budget-banner")).toBeNull();
  });

  it("is a danger alert (light text on a soft danger background, no border) with the same text", () => {
    render(<BudgetBanner budget={BUDGET} />);
    const banner = screen.getByTestId("budget-banner");
    expect(banner).toHaveAttribute("role", "alert");
    expect(banner).toHaveTextContent("本月 AI 花費 US$10.50 已達上限 US$10，系統已停止呼叫 AI");
    expect(banner).toHaveClass("text-danger");
    expect(banner).toHaveClass("bg-danger-base/20");
    expect(banner.className).not.toMatch(/\bborder\b/);
  });

  it("formats whole dollars without decimals", () => {
    expect(formatUsd(10)).toBe("US$10");
    expect(formatUsd(10.5)).toBe("US$10.50");
  });
});
