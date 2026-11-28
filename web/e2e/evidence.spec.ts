/**
 * The number table: a sentence left out by the per-report limit is not "number not found".
 * Reports 13 and 14 come from tests/e2e_seed.py; tests/test_e2e_seed.py checks their rows.
 */
import { expect, test, type Page } from "@playwright/test";
import { collectPageErrors, login } from "./helpers";

const OMITTED = "對照省略：請看原文連結";
const NOT_FOUND = "原文找不到這個數字";

async function openReport(page: Page, id: number) {
  await page.goto(`/reports/${id}`);
  await login(page);
  await expect(page).toHaveURL(new RegExp(`/reports/${id}$`));
  return page.getByTestId("number-evidence");
}

test("number table: a sentence left out by the limit is grey text, not red", async ({ page }) => {
  const errors = collectPageErrors(page);
  const table = await openReport(page, 13);
  const rows = table.getByTestId("evidence-row");
  await expect(rows).toHaveCount(2);

  // The first sentence fits: shown with the number highlighted.
  const shown = rows.nth(0).locator("td").nth(3);
  await expect(shown).toHaveText("甲公司年營收達 1,250 億元。");
  await expect(shown.locator("mark")).toHaveText("1,250 億元");

  // The second one does not fit in 30% of this short text.
  const omitted = rows.nth(1).locator("td").nth(3);
  await expect(omitted).toHaveText(OMITTED);
  await expect(omitted.locator("span")).toHaveClass(/text-slate-500/);
  await expect(table.getByText(NOT_FOUND)).toHaveCount(0);
  await expect(table.getByText("乙公司年出貨")).toHaveCount(0);

  expect(errors).toEqual([]);
});

test("number table: a number that is not in the source stays red", async ({ page }) => {
  const errors = collectPageErrors(page);
  const table = await openReport(page, 14);
  const rows = table.getByTestId("evidence-row");
  await expect(rows).toHaveCount(1);

  const missing = rows.nth(0).locator("td").nth(3);
  await expect(missing).toHaveText(NOT_FOUND);
  await expect(missing.locator("span")).toHaveClass(/text-red-700/);
  await expect(table.getByText(OMITTED)).toHaveCount(0);

  expect(errors).toEqual([]);
});
