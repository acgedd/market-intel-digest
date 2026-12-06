/**
 * Motion design (docs/features/motion.feature): success toasts and checks in a real browser against the real backend
 * and the test database. Reports 2, 3 and 4 are 高/中 and 未決定 in the seed (tests/e2e_seed.py); every test puts
 * them back to 未決定, as curate.spec.ts does. The settings test puts the hour back itself.
 */
import { expect, test, type Page } from "@playwright/test";
import { collectPageErrors, login } from "./helpers";

const REPORTS = [2, 3, 4];

test.afterEach(async ({ page, baseURL }) => {
  const headers = { "X-MIR-Request": "1", Origin: new URL(baseURL ?? "http://127.0.0.1:5174").origin };
  for (const id of REPORTS) {
    const res = await page.request.put(`/api/reports/${id}/decision`, { headers, data: { decision: "undecided" } });
    if (!res.ok() && res.status() !== 401) throw new Error(`clean-up ${id} failed: HTTP ${res.status()}`);
  }
});

async function openCurate(page: Page): Promise<void> {
  await page.goto("/curate");
  await login(page);
  await expect(page.getByRole("heading", { name: "挑選與歸類" })).toBeVisible();
}

const controls = (page: Page, id: number) => page.locator(`[data-testid="curation-controls"][data-report-id="${id}"]`);
const adopt = async (page: Page, id: number) => {
  await controls(page, id).getByRole("button", { name: "採用", exact: true }).click();
  await expect(controls(page, id).getByRole("button", { name: "採用", exact: true })).toHaveAttribute("aria-pressed", "true");
};
const adoptToasts = (page: Page) => page.locator('[data-testid="toast"][data-kind="adopt"]');

test("M-02 adopting three reports in a row gives one toast 已採用 3 篇, and each card shows its check", async ({ page }) => {
  const errors = collectPageErrors(page);
  await openCurate(page);
  for (const id of REPORTS) {
    await adopt(page, id);
    await expect(controls(page, id).getByTestId("saved-tick")).toBeAttached();
  }
  await expect(adoptToasts(page)).toHaveCount(1);
  await expect(adoptToasts(page)).toHaveText("已採用 3 篇");
  // bottom right on a wide screen
  const box = (await adoptToasts(page).boundingBox())!;
  const viewport = page.viewportSize()!;
  expect(box.x + box.width).toBeGreaterThan(viewport.width - 60);
  expect(box.y + box.height).toBeGreaterThan(viewport.height - 80);
  // and it leaves by itself
  await expect(adoptToasts(page)).toHaveCount(0, { timeout: 6000 });
  expect(errors).toEqual([]);
});

test("M-12 with reduced motion the toast still shows, without any movement", async ({ page }) => {
  await page.emulateMedia({ reducedMotion: "reduce" });
  const errors = collectPageErrors(page);
  await openCurate(page);
  await adopt(page, 2);
  await expect(adoptToasts(page)).toHaveText("已採用");
  const transform = await adoptToasts(page).evaluate((el) => getComputedStyle(el).transform);
  expect(["none", "matrix(1, 0, 0, 1, 0, 0)"]).toContain(transform);
  const title = page.getByRole("heading", { name: "挑選與歸類" }).locator("span");
  const titleTransform = await title.evaluate((el) => getComputedStyle(el).transform);
  expect(["none", "matrix(1, 0, 0, 1, 0, 0)"]).toContain(titleTransform);
  expect(errors).toEqual([]);
});

test("M-13 on a 375px screen the toast is at the top, centred, and the page does not scroll sideways", async ({ page }) => {
  await page.setViewportSize({ width: 375, height: 800 });
  const errors = collectPageErrors(page);
  await openCurate(page);
  await adopt(page, 2);
  await expect(adoptToasts(page)).toHaveText("已採用");
  const box = (await adoptToasts(page).boundingBox())!;
  expect(box.y).toBeLessThan(160);
  expect(Math.abs(box.x + box.width / 2 - 375 / 2)).toBeLessThan(4);
  const sideways = await page.evaluate(() => document.documentElement.scrollWidth > document.documentElement.clientWidth);
  expect(sideways).toBe(false);
  expect(errors).toEqual([]);
});

test("M-09 saving settings shows 已儲存 in place and the toast 設定已儲存", async ({ page }) => {
  const errors = collectPageErrors(page);
  await page.goto("/settings");
  await login(page);
  await expect(page.getByRole("heading", { name: "設定", level: 1 })).toBeVisible();
  const hour = page.getByLabel("時", { exact: true });
  const save = page.getByRole("button", { name: "儲存設定" });
  const before = await hour.inputValue();
  await hour.fill(before === "5" ? "6" : "5");
  await save.click();
  await expect(page.getByText("已儲存", { exact: true })).toBeVisible();
  await expect(page.locator('[data-testid="toast"][data-kind="settings_saved"]')).toHaveText("設定已儲存");
  // put the hour back: a second save merges into the same toast
  await hour.fill(before);
  await save.click();
  await expect(page.locator('[data-testid="toast"][data-kind="settings_saved"]')).toHaveText("設定已儲存（2 次）");
  expect(errors).toEqual([]);
});
