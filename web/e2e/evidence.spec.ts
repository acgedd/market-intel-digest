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
  await expect(omitted.locator("span")).toHaveClass(/text-fg-sub/);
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
  await expect(missing.locator("span")).toHaveClass(/text-danger/);
  await expect(table.getByText(OMITTED)).toHaveCount(0);

  expect(errors).toEqual([]);
});

test("English version: a saved one is shown in English, Chinese is one click back", async ({ page }) => {
  // Report 1 has a saved English version (tests/e2e_seed.py). Never press 產生英文版 here: with a
  // key in the developer's .env that would call Claude and cost money.
  const errors = collectPageErrors(page);
  await openReport(page, 1);
  await page.getByRole("button", { name: "English" }).click();
  await expect(page).toHaveURL(/\/reports\/1\?lang=en$/);
  const english = page.getByTestId("english");
  await expect(english).toContainText("1.25 billion US dollars");
  // reader names follow the i18n glossary (PM, Executive; not "Product management")
  await expect(english.getByRole("cell", { name: "Executive", exact: true })).toBeVisible();
  await page.reload();
  await expect(page.getByTestId("english")).toContainText("1.25 billion US dollars");
  await page.getByRole("button", { name: "中文" }).click();
  await expect(page).toHaveURL(/\/reports\/1$/);
  await expect(page.getByText("全球工業乙太網路交換器市場規模達 12.5 億美元，預估年成長 8.2%。")).toBeVisible();
  expect(errors).toEqual([]);
});
