import { useT } from "../lib/i18n";
import type { SettingsBudget } from "../lib/types";
import { ALERT_DANGER } from "../lib/ui";

/** US$ for limits: whole numbers as they are, otherwise two decimals ("US$10", "US$10.50"). */
export function formatUsd(value: number): string {
  return Number.isInteger(value) ? `US$${value}` : `US$${value.toFixed(2)}`;
}

/** The red banner shown on the settings page and on the live-activity page when the monthly AI budget is used up. */
export function BudgetBanner({ budget }: { budget: SettingsBudget }) {
  const t = useT();
  if (!budget.exceeded) return null;
  return (
    <p
      role="alert"
      data-testid="budget-banner"
      className={`${ALERT_DANGER} font-medium`}
    >
      {t("budget.banner", { spent: formatUsd(budget.month_spent_usd), limit: formatUsd(budget.monthly_limit_usd) })}
    </p>
  );
}
