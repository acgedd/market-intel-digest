/**
 * Report detail page (/reports/:id) and the old report list address. The list page is gone: /reports now goes to
 * /curate (the filters of the list are tested in curate-filters.spec.ts).
 */
import { expect, test } from "@playwright/test";
import { collectPageErrors, login } from "./helpers";

test("login → 挑選與歸類 → detail → back to the filtered list → logout → login needed again", async ({ page }) => {
  const errors = collectPageErrors(page);

  // Not logged in: the page sends us to the login page and remembers it.
  await page.goto("/curate");
  await expect(page).toHaveURL(/\/login\?next=%2Fcurate$/);

  await login(page, "not-the-password-123");
  await expect(page.getByRole("alert")).toHaveText("帳號或密碼錯誤");

  await login(page);
  await expect(page).toHaveURL(/\/curate$/);

  // The same filtered list the old report page had: only 中, subfolder Technology.
  await page.getByLabel("相關度：高").click();
  await page.getByRole("group", { name: "篩選" }).getByLabel("子資料夾").selectOption("Technology");
  await expect(page).toHaveURL(/category=Technology/);
  const total = page.getByTestId("curate-total");
  await expect(total).toHaveText("共 1 篇，第 1 / 1 頁");

  // Detail: warning area and the number table.
  await page.getByRole("link", { name: "E2E 03 需要人工確認的技術文章" }).click();
  await expect(page).toHaveURL(/\/reports\/3$/);
  const warnings = page.getByTestId("warnings");
  await expect(warnings).toContainText("需人工確認");
  await expect(warnings).toContainText("數字 3 在原文找不到");
  await expect(page.getByTestId("number-evidence")).toBeVisible();
  await expect(page.getByTestId("evidence-row").first()).toBeVisible();
  const source = page.getByRole("link", { name: "https://tech-news.example.org/e2e/3" });
  await expect(source).toHaveAttribute("target", "_blank");
  await expect(source).toHaveAttribute("rel", "noopener noreferrer");

  // Back: the filtered curate list again.
  await page.getByRole("link", { name: "← 回到挑選與歸類" }).click();
  await expect(page).toHaveURL(/\/curate\?.*category=Technology/);
  await expect(total).toHaveText("共 1 篇，第 1 / 1 頁");

  // A report with numbers found in the source: highlighted; a snippet-only report: orange warning.
  await page.goto("/reports/1");
  await expect(page.getByTestId("number-evidence").locator("mark").first()).toBeVisible();
  await page.goto("/reports/2");
  await expect(page.getByTestId("warnings")).toContainText("僅依搜尋摘要");

  // A report that does not exist: the way back is the curate list.
  await page.goto("/reports/99999");
  await expect(page.getByTestId("empty")).toContainText("找不到這篇報告（#99999）");
  await page.getByTestId("empty").getByRole("link", { name: "回到挑選與歸類" }).click();
  await expect(page).toHaveURL(/\/curate$/);

  // Logout, then the page needs login again.
  await page.getByRole("button", { name: "登出" }).click();
  await expect(page).toHaveURL(/\/login$/);
  await page.goto("/curate");
  await expect(page).toHaveURL(/\/login\?next=%2Fcurate$/);
  await expect(page.getByRole("button", { name: "登入" })).toBeVisible();

  expect(errors).toEqual([]);
});

test("the old /reports address goes to /curate and keeps the filters", async ({ page }) => {
  const errors = collectPageErrors(page);
  await page.goto("/login");
  await login(page);
  await expect(page).toHaveURL(/\/activity$/);

  await page.goto("/reports?relevance=高");
  await expect(page).toHaveURL(/\/curate\?relevance=%E9%AB%98$/);
  await expect(page.getByLabel("相關度：高")).toBeChecked();
  await expect(page.getByLabel("相關度：中")).not.toBeChecked();

  // no filters: the plain /curate
  await page.goto("/reports");
  await expect(page).toHaveURL(/\/curate$/);
  await expect(page.getByTestId("curate-total")).toBeVisible();

  expect(errors).toEqual([]);
});
