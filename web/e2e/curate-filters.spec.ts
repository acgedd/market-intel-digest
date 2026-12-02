/**
 * Filters of the 挑選與歸類 page (/curate) against the real backend and the test database. These are the filter
 * checks the old 「最近的報告」 page had: hidden reports, filters kept in the URL and on reload, a login that
 * expires on a filtered page, and typing a domain while clicking a checkbox.
 */
import { expect, test } from "@playwright/test";
import { collectPageErrors, login } from "./helpers";

test("filters live in the URL (kept on reload), hidden reports show with their labels", async ({ page }) => {
  const errors = collectPageErrors(page);
  await page.goto("/curate");
  await login(page);
  await expect(page).toHaveURL(/\/curate$/);

  // Default view: 高 and 中, without excluded / near duplicates / 內容不足.
  const total = page.getByTestId("curate-total");
  await expect(total).toHaveText("共 7 篇，第 1 / 1 頁");
  await expect(page.getByLabel("相關度：高")).toBeChecked();
  await expect(page.getByLabel("相關度：中")).toBeChecked();
  await expect(page.getByLabel("相關度：低")).not.toBeChecked();
  // E2E 08 and 09 are hidden. E2E 07 (a near duplicate) is adopted in the seed, and the curate list never hides
  // an adopted report (the export includes it), so it is the 7th.
  await expect(page.getByRole("link", { name: "E2E 08 內容不足的報告" })).toHaveCount(0);
  await expect(page.getByRole("link", { name: "E2E 09 已排除的社群貼文" })).toHaveCount(0);
  await expect(page.getByRole("link", { name: "E2E 07 近似重複的轉載" })).toHaveCount(1);

  // Show the hidden ones: they appear with their labels.
  await page.getByLabel("也顯示排除、近似重複、內容不足").click();
  await expect(page).toHaveURL(/hidden=1/);
  await expect(total).toHaveText("共 9 篇，第 1 / 1 頁");
  await expect(page.getByTestId("curate-row").filter({ hasText: "E2E 07" })).toContainText("近似重複");
  await expect(page.getByTestId("curate-row").filter({ hasText: "E2E 08" })).toContainText("內容不足");
  await expect(page.getByTestId("curate-row").filter({ hasText: "E2E 09" })).toContainText("已排除");
  await page.getByLabel("也顯示排除、近似重複、內容不足").click();
  await expect(total).toHaveText("共 7 篇，第 1 / 1 頁");

  // Change filters: only 中, subfolder Technology. The URL follows.
  await page.getByLabel("相關度：高").click();
  await expect(page).toHaveURL(/relevance=%E4%B8%AD/);
  await expect(page.getByLabel("相關度：高")).not.toBeChecked();
  await page.getByRole("group", { name: "篩選" }).getByLabel("子資料夾").selectOption("Technology");
  await expect(page).toHaveURL(/category=Technology/);
  await expect(page).toHaveURL(/relevance=%E4%B8%AD/); // the first filter is still there
  await expect(total).toHaveText("共 1 篇，第 1 / 1 頁");

  // Reload: the filters are still there.
  await page.reload();
  await expect(page.getByLabel("相關度：高")).not.toBeChecked();
  await expect(page.getByLabel("相關度：中")).toBeChecked();
  await expect(page.getByRole("group", { name: "篩選" }).getByLabel("子資料夾")).toHaveValue("Technology");
  await expect(total).toHaveText("共 1 篇，第 1 / 1 頁");

  expect(errors).toEqual([]);
});

test("login expires while on a filtered page: the next API call goes back to login and returns there", async ({
  page,
  context,
}) => {
  await page.goto("/login");
  await login(page);
  await expect(page).toHaveURL(/\/activity$/);
  await page.goto("/curate?category=Technology");
  await expect(page.getByTestId("curate-total")).toHaveText("共 1 篇，第 1 / 1 頁");

  await context.clearCookies(); // the server no longer sees a login
  await page.getByLabel("相關度：低").click(); // the next API call answers 401

  await expect(page).toHaveURL(/\/login\?next=/);
  const next = new URL(page.url()).searchParams.get("next") ?? "";
  expect(next).toContain("/curate?");
  expect(next).toContain("category=Technology");
  await expect(page.getByText("登入已過期，請重新登入")).toBeVisible();

  await login(page);
  await expect(page).toHaveURL(/\/curate\?.*category=Technology/);
  await expect(page.getByLabel("相關度：低")).toBeChecked();
});

test("typing a domain and clicking a checkbox right away keeps both filters", async ({ page }) => {
  const errors = collectPageErrors(page);
  await page.goto("/login");
  await login(page);
  await expect(page).toHaveURL(/\/activity$/);
  await page.goto("/curate");
  await expect(page.getByTestId("curate-total")).toHaveText("共 7 篇，第 1 / 1 頁");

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
