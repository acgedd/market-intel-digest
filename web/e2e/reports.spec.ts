import { expect, test } from "@playwright/test";
import { collectPageErrors, login } from "./helpers";

test("login → report list → filters in the URL (kept on reload) → detail → logout → login needed again", async ({
  page,
}) => {
  const errors = collectPageErrors(page);

  // Not logged in: the report page sends us to the login page and remembers it.
  await page.goto("/reports");
  await expect(page).toHaveURL(/\/login\?next=%2Freports$/);

  await login(page, "not-the-password-123");
  await expect(page.getByRole("alert")).toHaveText("帳號或密碼錯誤");

  await login(page);
  await expect(page).toHaveURL(/\/reports$/);

  // Default view: 高 and 中, without excluded / near duplicates / 內容不足.
  const total = page.getByTestId("report-total");
  await expect(total).toHaveText("共 6 篇，第 1 / 1 頁");
  await expect(page.getByLabel("相關度：高")).toBeChecked();
  await expect(page.getByLabel("相關度：中")).toBeChecked();
  await expect(page.getByLabel("相關度：低")).not.toBeChecked();
  await expect(page.getByRole("link", { name: "E2E 07 近似重複的轉載" })).toHaveCount(0);

  // Show the hidden ones: they appear with their labels.
  await page.getByLabel("也顯示排除、近似重複、內容不足").click();
  await expect(page).toHaveURL(/hidden=1/);
  await expect(total).toHaveText("共 9 篇，第 1 / 1 頁");
  await expect(page.getByTestId("report-row").filter({ hasText: "E2E 07" })).toContainText("近似重複");
  await expect(page.getByTestId("report-row").filter({ hasText: "E2E 08" })).toContainText("內容不足");
  await expect(page.getByTestId("report-row").filter({ hasText: "E2E 09" })).toContainText("已排除");
  await page.getByLabel("也顯示排除、近似重複、內容不足").click();
  await expect(total).toHaveText("共 6 篇，第 1 / 1 頁");

  // Change filters: only 中, category Technology. The URL follows.
  await page.getByLabel("相關度：高").click();
  await expect(page).toHaveURL(/relevance=%E4%B8%AD/);
  // The router renders each URL change at once (main.tsx). This check is kept as a screen check;
  // the test "typing a domain and clicking a checkbox right away" covers fast changes.
  await expect(page.getByLabel("相關度：高")).not.toBeChecked();
  await page.getByLabel("類別").selectOption("Technology");
  await expect(page).toHaveURL(/category=Technology/);
  await expect(page).toHaveURL(/relevance=%E4%B8%AD/); // the first filter is still there
  await expect(total).toHaveText("共 1 篇，第 1 / 1 頁");

  // Reload: the filters are still there.
  await page.reload();
  await expect(page.getByLabel("相關度：高")).not.toBeChecked();
  await expect(page.getByLabel("相關度：中")).toBeChecked();
  await expect(page.getByLabel("類別")).toHaveValue("Technology");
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

  // Back: the filtered list again.
  await page.getByRole("link", { name: "← 回到報告清單" }).click();
  await expect(page).toHaveURL(/category=Technology/);
  await expect(total).toHaveText("共 1 篇，第 1 / 1 頁");

  // A report with numbers found in the source: highlighted; a snippet-only report: orange warning.
  await page.goto("/reports/1");
  await expect(page.getByTestId("number-evidence").locator("mark").first()).toBeVisible();
  await page.goto("/reports/2");
  await expect(page.getByTestId("warnings")).toContainText("僅依搜尋摘要");

  // Logout, then the report page needs login again.
  await page.getByRole("button", { name: "登出" }).click();
  await expect(page).toHaveURL(/\/login$/);
  await page.goto("/reports");
  await expect(page).toHaveURL(/\/login\?next=%2Freports$/);
  await expect(page.getByRole("button", { name: "登入" })).toBeVisible();

  expect(errors).toEqual([]);
});

test("login expires while on a filtered page: the next API call goes back to login and returns there", async ({
  page,
  context,
}) => {
  await page.goto("/login");
  await login(page);
  await expect(page).toHaveURL(/\/activity$/);
  await page.goto("/reports?category=Technology");
  await expect(page.getByTestId("report-total")).toHaveText("共 1 篇，第 1 / 1 頁");

  await context.clearCookies(); // the server no longer sees a login
  await page.getByLabel("相關度：低").click(); // the next API call answers 401

  await expect(page).toHaveURL(/\/login\?next=/);
  const next = new URL(page.url()).searchParams.get("next") ?? "";
  expect(next).toContain("/reports?");
  expect(next).toContain("category=Technology");
  await expect(page.getByText("登入已過期，請重新登入")).toBeVisible();

  await login(page);
  await expect(page).toHaveURL(/\/reports\?.*category=Technology/);
  await expect(page.getByLabel("相關度：低")).toBeChecked();
});

test("typing a domain and clicking a checkbox right away keeps both filters", async ({ page }) => {
  const errors = collectPageErrors(page);
  await page.goto("/login");
  await login(page);
  await expect(page).toHaveURL(/\/activity$/);
  await page.goto("/reports");
  await expect(page.getByTestId("report-total")).toHaveText("共 6 篇，第 1 / 1 頁");

  // fill() does not blur. The click blurs the box (which applies the domain) and ticks the box
  // in the same moment, with no wait in between.
  await page.getByLabel("來源網域").fill("news.example.com");
  await page.getByLabel("相關度：低").click();

  await expect(page).toHaveURL(/source=news\.example\.com/);
  await expect(page).toHaveURL(/relevance=%E4%BD%8E/);
  await expect(page.getByLabel("相關度：低")).toBeChecked();
  await expect(page.getByLabel("來源網域")).toHaveValue("news.example.com");

  // The other order: untick a box, then type a domain and apply it at once. (The 套用 button,
  // not Enter: in WebKit, Enter in a box with a suggestion list can pick a suggestion instead.)
  await page.getByLabel("相關度：高").click();
  await page.getByLabel("來源網域").fill("expo.example.com");
  await page.getByRole("button", { name: "套用" }).click();
  await expect(page).toHaveURL(/source=expo\.example\.com/);
  await expect(page.getByLabel("相關度：高")).not.toBeChecked();
  await expect(page.getByLabel("相關度：低")).toBeChecked();
  expect(new URL(page.url()).searchParams.getAll("relevance")).not.toContain("高");

  expect(errors).toEqual([]);
});
