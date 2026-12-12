/**
 * Full report part A (docs/features/full_report.feature): FR-07 the type filter, FR-08 the order, FR-11 changing the type
 * by hand, against the real backend and the test database. The seed has no content types, so this spec adds five
 * reports before its tests and takes them away again afterwards (tests/e2e_seed.py add-full-report-rows and
 * remove-full-report-rows), so the counts and the order the other specs check stay the same.
 *   101 Full Report (found 12/01), 102 Full Report (12/03), 103 News (12/05), 104 Short Article (12/04),
 *   105 no type. All are 相關度 高, so the default view shows them.
 * Elements this spec relies on: the filter group 篩選 with a select 類型; on each card (data-testid="curate-row") the
 * selects 類型 and, for a Full Report, 取得方式; data-testid saved-tick and toast; the manual mark 人工.
 */
import { execFileSync } from "node:child_process";
import path from "node:path";
import { expect, test, type Page } from "@playwright/test";
import { collectPageErrors, login, seed } from "./helpers";

const T101 = "E2E FR 101 完整報告甲";
const T102 = "E2E FR 102 完整報告乙";
const T103 = "E2E FR 103 新聞稿";

let activityMarker = 0;

function runSeed(args: string[]): string {
  const root = process.env.MIR_ROOT ?? path.resolve(process.cwd(), "..");
  return execFileSync(process.env.MIR_PYTHON ?? "python", [path.join(root, "tests", "e2e_seed.py"), ...args], {
    cwd: root,
    encoding: "utf8",
    env: { ...process.env, PYTHONPATH: path.join(root, "src"), PYTHONIOENCODING: "utf-8" },
  }).trim();
}

test.beforeAll(() => {
  activityMarker = Number(runSeed(["max-activity-id", "--db", seed.db]));
  runSeed(["add-full-report-rows", "--db", seed.db]);
});

test.afterAll(() => {
  runSeed(["remove-full-report-rows", "--db", seed.db, "--after-activity", String(activityMarker)]);
});

async function openCurate(page: Page, query = ""): Promise<void> {
  await page.goto(`/curate${query}`);
  await login(page);
  await expect(page).toHaveURL(/\/curate/);
  await expect(page.getByTestId("curate-total")).toBeVisible();
}

const filterBar = (page: Page) => page.getByRole("group", { name: "篩選" });
const rowOf = (page: Page, title: string) => page.getByTestId("curate-row").filter({ hasText: title });

test("FR-07 the type filter shows only the Full Reports, the address keeps it, and a reload still applies it", async ({ page }) => {
  const errors = collectPageErrors(page);
  await openCurate(page);
  await filterBar(page).getByLabel("類型").selectOption("full_report");
  await expect(page).toHaveURL(/content_type=full_report/);
  await expect(page.getByTestId("curate-total")).toHaveText("共 2 篇，第 1 / 1 頁");
  await expect(page.getByTestId("curate-row")).toHaveCount(2);
  await expect(rowOf(page, T101)).toBeVisible();
  await expect(rowOf(page, T102)).toBeVisible();
  await expect(rowOf(page, T103)).toHaveCount(0);

  await page.reload();
  await expect(filterBar(page).getByLabel("類型")).toHaveValue("full_report");
  await expect(page.getByTestId("curate-total")).toHaveText("共 2 篇，第 1 / 1 頁");
  await expect(page.getByTestId("curate-row")).toHaveCount(2);

  // 未判斷 finds the report that has no type (and does not find the others)
  await filterBar(page).getByLabel("類型").selectOption("none");
  await expect(page).toHaveURL(/content_type=none/);
  await expect(page.getByTestId("curate-row").filter({ hasText: "E2E FR 105" })).toHaveCount(1);
  await expect(rowOf(page, T101)).toHaveCount(0);
  expect(errors).toEqual([]);
});

test("FR-08 a Full Report is above a newer News report, and the newer Full Report is first", async ({ page }) => {
  await openCurate(page);
  const titles = await page.getByTestId("curate-row").evaluateAll((rows) =>
    rows.map((row) => row.querySelector("a")?.textContent ?? ""),
  );
  expect(titles.slice(0, 2)).toEqual([T102, T101]); // both Full Reports, found 12/03 before 12/01
  expect(titles.indexOf(T103)).toBeGreaterThan(1); // the News report found 12/05 comes after them
});

test("FR-11 changing a News report to Full Report: manual mark, tick, toast, an access select; it stays after a reload", async ({ page }) => {
  const errors = collectPageErrors(page);
  await openCurate(page);
  const card = rowOf(page, T103);
  await expect(card.getByTestId("content-type-chip")).toHaveText("News");
  await expect(card.getByRole("combobox", { name: "取得方式" })).toHaveCount(0); // not a Full Report: no access select

  await card.getByRole("combobox", { name: "類型" }).selectOption("full_report");
  await expect(card.getByRole("combobox", { name: "類型" })).toHaveValue("full_report");
  await expect(card.getByText("人工", { exact: true })).toBeVisible();
  await expect(card.getByTestId("saved-tick")).toBeAttached();
  // the 已登入 toast of the login just before is still around: look at the others
  await expect(page.locator('[data-testid="toast"]:not([data-kind="signed_in"])')).toHaveCount(1);
  await expect(card.getByTestId("content-type-chip")).toHaveText("Full Report");
  await expect(card.getByTestId("report-access-chip")).toHaveText("未確認");
  await expect(card.getByRole("combobox", { name: "取得方式" })).toHaveValue("auto");

  await page.reload();
  const again = rowOf(page, T103);
  await expect(again.getByRole("combobox", { name: "類型" })).toHaveValue("full_report");
  await expect(again.getByText("人工", { exact: true })).toBeVisible();
  // a manual Full Report now sorts into the front: above the (newer) other reports
  const titles = await page.getByTestId("curate-row").evaluateAll((rows) => rows.map((row) => row.querySelector("a")?.textContent ?? ""));
  expect(titles.slice(0, 3).sort()).toEqual([T101, T102, T103].sort());
  expect(errors).toEqual([]);
});
