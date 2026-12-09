/**
 * 「已用於電子報」 (docs/features/newsletter_used.feature): NU-06, NU-11, NU-16, NU-18 against the real backend and the
 * test database (tests/e2e_seed.py). The backend has no AI key, so nothing can be generated here: the seed writes the
 * "was used" state itself. Report 2 (E2E 02) was used in a newsletter on the Wednesday of last week and not added back
 * (tests/e2e_seed.py USED_REPORT_ID). It is undecided in the seed; the tests that need it in the newsletter page adopt
 * it through the API. After every test (also a failed one) it is put back to 未決定 and its newsletter_use row is
 * restored (`e2e_seed.py reset-newsletter-use`), so the other specs and the second browser see the seeded data.
 */
import { execFileSync } from "node:child_process";
import path from "node:path";
import { expect, test, type Locator, type Page } from "@playwright/test";
import { collectPageErrors, login, seed } from "./helpers";

const REPORT_ID = 2;
const TITLE = "E2E 02 只有搜尋摘要的市場報告";
const TITLE_1 = "E2E 01 工業交換器市場規模報告";

/** Wednesday of last week in Taiwan (Asia/Taipei), as YYYY-MM-DD: the date the seed gives report 2. */
function usedOn(now = new Date()): string {
  const parts = Object.fromEntries(
    new Intl.DateTimeFormat("en-US", { timeZone: "Asia/Taipei", year: "numeric", month: "2-digit", day: "2-digit", weekday: "short" })
      .formatToParts(now)
      .map((p) => [p.type, p.value]),
  );
  const sinceMonday = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"].indexOf(parts.weekday);
  const day = new Date(Date.UTC(Number(parts.year), Number(parts.month) - 1, Number(parts.day)));
  day.setUTCDate(day.getUTCDate() - sinceMonday - 7 + 2);
  return day.toISOString().slice(0, 10);
}
const USED_ON = usedOn();
const MM_DD = `${USED_ON.slice(5, 7)}/${USED_ON.slice(8, 10)}`;
const LABEL_ZH = `已用於 ${MM_DD} 電子報`;
const LABEL_EN = `Used in the ${MM_DD} newsletter`;

const writeHeaders = (baseURL: string | undefined) => ({
  "X-MIR-Request": "1",
  Origin: new URL(baseURL ?? "http://127.0.0.1:5174").origin,
});

function resetSeededUse(): void {
  const root = process.env.MIR_ROOT ?? path.resolve(process.cwd(), "..");
  execFileSync(process.env.MIR_PYTHON ?? "python", [path.join(root, "tests", "e2e_seed.py"), "reset-newsletter-use", "--db", seed.db], {
    cwd: root,
    encoding: "utf8",
    env: { ...process.env, PYTHONPATH: path.join(root, "src"), PYTHONIOENCODING: "utf-8" },
  });
}

test.afterEach(async ({ page, baseURL }) => {
  // 401: the test failed before login, so nothing was adopted
  const res = await page.request.put(`/api/reports/${REPORT_ID}/decision`, {
    headers: writeHeaders(baseURL),
    data: { decision: "undecided" },
  });
  if (!res.ok() && res.status() !== 401) throw new Error(`clean-up of report ${REPORT_ID} failed: HTTP ${res.status()}`);
  resetSeededUse();
});

async function open(page: Page, url: string, heading: string): Promise<void> {
  await page.goto(url);
  await login(page);
  await expect(page.getByRole("heading", { name: heading, level: 1 })).toBeVisible();
}

async function adopt(page: Page, baseURL: string | undefined): Promise<void> {
  const res = await page.request.put(`/api/reports/${REPORT_ID}/decision`, {
    headers: writeHeaders(baseURL),
    data: { decision: "adopted" },
  });
  expect(res.ok(), `adopt report ${REPORT_ID}: HTTP ${res.status()}`).toBe(true);
}

const excludedRow = (page: Page): Locator => page.getByTestId("excluded-list").getByRole("listitem").filter({ hasText: TITLE });
const planned = (page: Page): Locator => page.getByTestId("planned-list");
const card = (page: Page, title: string): Locator => page.getByTestId("curate-row").filter({ hasText: title });

test("NU-16 the curate card shows a plain grey 「已用於 MM/DD 電子報」 label and no button; the numbers do not change", async ({ page }) => {
  const errors = collectPageErrors(page);
  await open(page, "/curate", "挑選與歸類");

  const used = card(page, TITLE);
  await expect(used).toBeVisible();
  const chip = used.getByText(LABEL_ZH, { exact: true });
  await expect(chip).toBeVisible();
  // the same plain grey block as the other status labels (the 分類 / 可用於電子報 label of report 1), no border
  const plain = card(page, TITLE_1).locator('[data-badge="eligible"]');
  await expect(plain).toBeVisible();
  const style = (el: Locator) =>
    el.evaluate((node) => {
      const s = getComputedStyle(node);
      return { background: s.backgroundColor, border: s.borderTopWidth, color: s.color };
    });
  const chipStyle = await style(chip);
  const plainStyle = await style(plain);
  expect(chipStyle.background).toBe(plainStyle.background);
  expect(chipStyle.color).toBe(plainStyle.color);
  expect(chipStyle.border).toBe("0px");
  // it is in the tag row of the upper part (before the line with the readers and the controls)
  const aboveReaders = await chip.evaluate((node) => {
    const article = node.closest("article")!;
    const readers = article.querySelector('[data-testid="reader-scores"]')!;
    return Boolean(node.compareDocumentPosition(readers) & Node.DOCUMENT_POSITION_FOLLOWING);
  });
  expect(aboveReaders).toBe(true);
  // no add-back button on the card; reports that were not used have no such label
  await expect(used.getByRole("button", { name: /加回|Add back/ })).toHaveCount(0);
  await expect(card(page, TITLE_1).getByText(/已用於/)).toHaveCount(0);
  // 已採用 is not touched by the label
  await expect(page.getByTestId("count-adopted")).toHaveText(/已採用\s*2/);
  await page.getByTestId("count-adopted").click();
  await expect(page.getByTestId("curate-total")).toHaveText("共 2 篇，第 1 / 1 頁");
  expect(errors).toEqual([]);
});

test("NU-06 a report used in an earlier week is left out of every newsletter and listed once with its reason", async ({ page, baseURL }) => {
  const errors = collectPageErrors(page);
  await open(page, "/newsletter", "電子報");
  await adopt(page, baseURL);
  await page.reload();
  await expect(page.getByRole("heading", { name: "電子報", level: 1 })).toBeVisible();

  // the seed date really is the Wednesday of last week
  const listed = await page.request.get("/api/curation/reports?page_size=100");
  const item = ((await listed.json()) as { items: { id: number; newsletter_used?: { date: string } | null }[] }).items.find((x) => x.id === REPORT_ID);
  expect(item?.newsletter_used).toEqual({ date: USED_ON });

  // listed once (not once per newsletter), with the reason, and with a button
  const rows = excludedRow(page);
  await expect(rows).toHaveCount(1);
  await expect(rows).toContainText(LABEL_ZH);
  await expect(rows.getByRole("button", { name: "加回", exact: true })).toBeVisible();
  // other left-out rows have no button (E2E 07 is a near-duplicate)
  const duplicate = page.getByTestId("excluded-list").getByRole("listitem").filter({ hasText: "E2E 07" });
  await expect(duplicate).toContainText("近似重複");
  await expect(duplicate.getByRole("button", { name: /加回/ })).toHaveCount(0);

  // report 2 is planned in none of the four newsletters (PM 3 and 主管 2 would have put it in two)
  for (const name of [/^業務/, /^研發/, /^產品經理/, /^高階主管/]) {
    await page.getByRole("tab", { name }).click();
    await expect(page.getByRole("tab", { name })).toHaveAttribute("aria-selected", "true");
    await expect(planned(page).getByRole("link", { name: TITLE })).toHaveCount(0);
  }
  expect(errors).toEqual([]);
});

test("NU-11 add back: the report moves to the planned list, a toast says so, the activity log has a row, the curate card loses its label", async ({
  page,
  baseURL,
}) => {
  const errors = collectPageErrors(page);
  await open(page, "/newsletter", "電子報");
  await adopt(page, baseURL);
  await page.reload();
  const row = excludedRow(page);
  await expect(row).toHaveCount(1);
  // the other browser's run may have left rows of its own: count before and after
  const returnRows = async () => {
    const res = await page.request.get("/api/activity?step=newsletter_return&page_size=100");
    return ((await res.json()) as { items: { step: string; reason: string | null }[] }).items;
  };
  const before = (await returnRows()).length;

  await row.getByRole("button", { name: "加回", exact: true }).click();

  // the row goes away; the report is planned in the PM newsletter now; the toast counts one report
  await expect(excludedRow(page)).toHaveCount(0);
  await expect(page.getByTestId("toast")).toHaveText("已加回 1 篇");
  await page.getByRole("tab", { name: /^產品經理/ }).click();
  await expect(planned(page).getByRole("link", { name: TITLE })).toBeVisible();

  // the server: one more activity row about this report (newest first), the mark is gone
  const rows = await returnRows();
  expect(rows).toHaveLength(before + 1);
  expect(rows[0].reason).toContain(`report=#${REPORT_ID}`);
  const listed = await page.request.get("/api/curation/reports?page_size=100");
  const item = ((await listed.json()) as { items: { id: number; newsletter_used?: { date: string } | null }[] }).items.find((x) => x.id === REPORT_ID);
  expect(item && "newsletter_used" in item ? item.newsletter_used : undefined).toBeNull();

  // the curate page: no label on its card any more
  await page.goto("/curate");
  await expect(card(page, TITLE)).toBeVisible();
  await expect(card(page, TITLE).getByText(/已用於/)).toHaveCount(0);

  // pressing again is not possible from the page; a second request answers 200 and writes no second row
  const again = await page.request.put(`/api/reports/${REPORT_ID}/newsletter-use`, { headers: writeHeaders(baseURL), data: { returned: true } });
  expect(again.status()).toBe(200);
  expect(await returnRows()).toHaveLength(before + 1);
  expect(errors).toEqual([]);
});

test("NU-18 English: the reason, the label, the button and the toast are English", async ({ page, baseURL }) => {
  const errors = collectPageErrors(page);
  await open(page, "/newsletter", "電子報");
  await adopt(page, baseURL);
  await page.evaluate(() => localStorage.setItem("mir.lang", "en"));
  await page.reload();
  await expect(page.getByRole("heading", { name: "Newsletter", level: 1 })).toBeVisible();

  const row = excludedRow(page);
  await expect(row).toHaveCount(1);
  await expect(row).toContainText(LABEL_EN);
  await expect(row).not.toContainText("已用於");
  await row.getByRole("button", { name: "Add back", exact: true }).click();
  await expect(excludedRow(page)).toHaveCount(0);
  await expect(page.getByTestId("toast")).toHaveText("Added back 1 report");

  // the curate card label, English, for a report that is used and not added back (the seeded state again)
  resetSeededUse();
  await page.request.put(`/api/reports/${REPORT_ID}/decision`, { headers: writeHeaders(baseURL), data: { decision: "undecided" } });
  await page.goto("/curate");
  await expect(card(page, TITLE).getByText(LABEL_EN, { exact: true })).toBeVisible();
  await expect(card(page, TITLE).getByText(/已用於/)).toHaveCount(0);
  expect(errors).toEqual([]);
});
