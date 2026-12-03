import type { SettingsBudget } from "../lib/types";

/** US$ for limits: whole numbers as they are, otherwise two decimals ("US$10", "US$10.50"). */
export function formatUsd(value: number): string {
  return Number.isInteger(value) ? `US$${value}` : `US$${value.toFixed(2)}`;
}

/** The red banner shown on the settings page and on the live-activity page when the monthly AI budget is used up. */
export function BudgetBanner({ budget }: { budget: SettingsBudget }) {
  if (!budget.exceeded) return null;
  return (
    <p
      role="alert"
      data-testid="budget-banner"
      className="rounded-md border border-red-300 bg-red-50 p-3 text-sm font-medium text-red-900"
    >
      本月 AI 花費 {formatUsd(budget.month_spent_usd)} 已達上限 {formatUsd(budget.monthly_limit_usd)}，系統已停止呼叫 AI
    </p>
  );
}
