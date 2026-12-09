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

/** Records the computed transform of each toast at the moment it is added (the first frame of its motion). */
async function watchToastTransforms(page: Page): Promise<void> {
  await page.evaluate(() => {
    const seen: string[] = [];
    (window as unknown as { __toastTransforms: string[] }).__toastTransforms = seen;
    new MutationObserver((records) => {
      for (const r of records)
        for (const node of r.addedNodes)
          if (node instanceof HTMLElement && node.dataset.testid === "toast") seen.push(getComputedStyle(node).transform);
    }).observe(document.body, { childList: true, subtree: true });
  });
}
const toastTransforms = (page: Page) => page.evaluate(() => (window as unknown as { __toastTransforms: string[] }).__toastTransforms);
const STILL = ["none", "matrix(1, 0, 0, 1, 0, 0)"];

test("M-12 with reduced motion the toast still shows, without any movement", async ({ page }) => {
  const errors = collectPageErrors(page);
  await openCurate(page);
  await watchToastTransforms(page);
  // normal motion first: the new toast starts 8px low (this shows the measurement can see movement)
  await adopt(page, 2);
  await expect(adoptToasts(page)).toHaveText("已採用");
  expect(STILL).not.toContain((await toastTransforms(page))[0]);
  await adoptToasts(page).click(); // close it, so the next success makes a new card
  await expect(adoptToasts(page)).toHaveCount(0);

  await page.emulateMedia({ reducedMotion: "reduce" });
  await adopt(page, 3);
  await expect(adoptToasts(page)).toHaveText("已採用");
  expect(STILL).toContain((await toastTransforms(page))[1]);
  // a new page: its title does not rise either
  await page.getByRole("link", { name: "設定" }).click();
  const title = page.getByRole("heading", { name: "設定", level: 1 }).locator("span");
  expect(STILL).toContain(await title.evaluate((el) => getComputedStyle(el).transform));
  expect(errors).toEqual([]);
});

test("M-13 on a 375px screen the toast is at the top, centred, and the page does not scroll sideways", async ({ page }) => {
  await page.setViewportSize({ width: 375, height: 800 });
  const errors = collectPageErrors(page);
  await openCurate(page);
  await adopt(page, 2);
  await expect(adoptToasts(page)).toHaveText("已採用");
  const box = (await adoptToasts(page).boundingBox())!;
  expect(box.y).toBeGreaterThanOrEqual(56); // under the 56px header, not over it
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

// ---------- M-17: the side menu opens and closes by width ----------

/** Click the menu button and record the menu's width on every frame for 500 ms (0 once it is gone). */
async function toggleAndTrace(page: Page): Promise<number[]> {
  return page.evaluate(async () => {
    const widths: number[] = [];
    (document.querySelector('[aria-controls="side-menu"]') as HTMLButtonElement).click();
    const end = performance.now() + 500;
    await new Promise<void>((done) => {
      const frame = () => {
        const menu = document.getElementById("side-menu");
        widths.push(menu ? menu.getBoundingClientRect().width : 0);
        if (performance.now() < end) requestAnimationFrame(frame);
        else done();
      };
      requestAnimationFrame(frame);
    });
    return widths;
  });
}

const between = (widths: number[]) => widths.filter((w) => w > 1 && w < 207);

test("M-17 the side menu closes and opens with a width animation", async ({ page }) => {
  const errors = collectPageErrors(page);
  await page.setViewportSize({ width: 1280, height: 800 });
  await openCurate(page);
  const menu = page.locator("#side-menu");
  await expect(menu).toBeVisible();
  expect(Math.round((await menu.boundingBox())!.width)).toBe(208);   // no motion on the first screen: full width

  const closing = await toggleAndTrace(page);
  expect(between(closing).length).toBeGreaterThan(0);                 // there were frames in between
  expect(closing.at(-1)).toBe(0);
  await expect(menu).toHaveCount(0);
  await expect(page.locator('[aria-controls="side-menu"]')).toHaveAttribute("aria-expanded", "false");

  const opening = await toggleAndTrace(page);
  expect(between(opening).length).toBeGreaterThan(0);
  expect(Math.round(opening.at(-1)!)).toBe(208);
  await expect(menu.getByRole("link", { name: "挑選與歸類" })).toBeVisible();
  expect(errors).toEqual([]);
});

test("M-17 with reduced motion the side menu appears and disappears at once", async ({ page }) => {
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.setViewportSize({ width: 1280, height: 800 });
  await openCurate(page);
  const closing = await toggleAndTrace(page);
  expect(between(closing)).toEqual([]);
  expect(closing.at(-1)).toBe(0);
  const opening = await toggleAndTrace(page);
  expect(between(opening)).toEqual([]);
  expect(Math.round(opening.at(-1)!)).toBe(208);
});
