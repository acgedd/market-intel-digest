/**
 * 電子報 page (/newsletter) against the real backend and the test database (tests/e2e_seed.py): reports 1 and 7
 * are adopted and one 研發 newsletter is saved (written for report 1, with a link and a line `<b>x</b>`).
 * The backend has no AI key (playwright.config.ts blanks ANTHROPIC_API_KEY), so 重新產生 must end in the 501 message
 * and never reach Claude. A 研發 newsletter that a test changed is put back through the API after every run (also a
 * failed one), so the other browser sees the seeded text.
 */
import { readFileSync } from "node:fs";
import { expect, test, type Page } from "@playwright/test";
import { collectPageErrors, login } from "./helpers";

const RD_TAB = /^研發/;
const TITLE_1 = "E2E 01 工業交換器市場規模報告";
const TITLE_7 = "E2E 07 近似重複的轉載";
const NO_KEY = "伺服器沒有設定 AI 的 API key，無法產生電子報";

interface Draft {
  markdown: string;
  updated_at: string;
  edited: boolean;
  stale: boolean;
}
interface State {
  issue_date: string;
  readers: { key: string; draft: Draft | null }[];
}

/** The 研發 text as it was when the test started; null until a test has logged in. */
let original: string | null = null;

const writeHeaders = (baseURL: string | undefined) => ({
  "X-MIR-Request": "1",
  Origin: new URL(baseURL ?? "http://127.0.0.1:5174").origin,
});

async function state(page: Page): Promise<State> {
  const res = await page.request.get("/api/newsletter");
  expect(res.ok()).toBe(true);
  return (await res.json()) as State;
}

test.afterEach(async ({ page, baseURL }) => {
  if (original === null) return; // the test failed before login: nothing was changed
  const text = original;
  original = null;
  const draft = (await state(page)).readers.find((r) => r.key === "rd")?.draft;
  if (!draft || draft.markdown === text) return;
  const res = await page.request.put("/api/newsletter/rd", {
    headers: writeHeaders(baseURL),
    data: { markdown: text, updated_at: draft.updated_at },
  });
  if (!res.ok()) throw new Error(`clean-up failed: HTTP ${res.status()}`);
});

/** Log in, remember the seeded 研發 text for the clean-up, open the 研發 tab. */
async function openRd(page: Page): Promise<string> {
  await page.goto("/newsletter");
  await login(page);
  await expect(page).toHaveURL(/\/newsletter$/);
  await expect(page.getByRole("heading", { name: "電子報", level: 1 })).toBeVisible();
  const draft = (await state(page)).readers.find((r) => r.key === "rd")?.draft;
  expect(draft, "the seed has a 研發 newsletter").toBeTruthy();
  original = draft!.markdown;
  await page.getByRole("tab", { name: RD_TAB }).click();
  await expect(page.getByRole("tab", { name: RD_TAB })).toHaveAttribute("aria-selected", "true");
  return original;
}

async function issueDate(page: Page): Promise<string> {
  const text = (await page.getByText(/^期別：/).textContent()) ?? "";
  const found = /\d{4}-\d{2}-\d{2}/.exec(text);
  expect(found, `issue date in "${text}"`).not.toBeNull();
  return found![0];
}

test("研發 tab shows the seeded newsletter; <b>x</b> is plain text; report 7 is listed as a duplicate", async ({ page }) => {
  const errors = collectPageErrors(page);
  const seeded = await openRd(page);
  expect(seeded).toContain("<b>x</b>");

  // the reports in this newsletter, with their score; the seeded newsletter is not stale
  await expect(page.getByTestId("planned-list").getByRole("link", { name: TITLE_1 })).toBeVisible();
  await expect(page.getByTestId("planned-list")).toContainText("2 分");
  await expect(page.getByTestId("stale-note")).toHaveCount(0);
  await expect(page.getByTestId("check-note")).toHaveCount(0);

  // editor and preview
  await expect(page.getByLabel("編輯內容")).toHaveValue(seeded);
  const preview = page.getByTestId("newsletter-preview");
  await expect(preview.getByRole("heading", { level: 1 })).toContainText("研發（R&D）電子報");
  await expect(preview.getByText("<b>x</b>")).toBeVisible();
  await expect(preview.locator("b")).toHaveCount(0);
  const link = preview.getByRole("link", { name: "原文連結" });
  await expect(link).toHaveAttribute("href", "https://example-research.com/e2e/1");
  await expect(link).toHaveAttribute("target", "_blank");
  await expect(link).toHaveAttribute("rel", /noopener/);

  // adopted but not in any newsletter
  const items = page.getByTestId("excluded-list").getByRole("listitem");
  await expect(items).toHaveCount(1);
  await expect(items.filter({ hasText: TITLE_7 })).toContainText("近似重複（和 #1 重複）");

  expect(errors).toEqual([]);
});

test("edit and save: the change is on the server (still there after a reload)", async ({ page }) => {
  const errors = collectPageErrors(page);
  const seeded = await openRd(page);
  const save = page.getByRole("button", { name: "儲存修改" });
  await expect(save).toBeDisabled(); // nothing changed yet
  const changed = `${seeded}\nE2E 修改：多加一行。\n`;
  await page.getByLabel("編輯內容").fill(changed);
  await expect(page.getByTestId("newsletter-preview").getByText("E2E 修改：多加一行。")).toBeVisible();
  await expect(save).toBeEnabled();
  await save.click();
  await expect(page.getByRole("status").filter({ hasText: "已儲存" })).toBeVisible();
  await expect(save).toBeDisabled();
  await expect(page.getByRole("tab", { name: RD_TAB })).toContainText("已修改");

  await page.reload();
  await page.getByRole("tab", { name: RD_TAB }).click();
  await expect(page.getByLabel("編輯內容")).toHaveValue(changed);
  await expect(page.getByTestId("newsletter-preview").getByText("E2E 修改：多加一行。")).toBeVisible();
  await expect(page.getByRole("tab", { name: RD_TAB })).toContainText("已修改");
  await expect(page.getByTestId("newsletter-preview").getByText("<b>x</b>")).toBeVisible();
  expect(errors).toEqual([]);
});

test("下載 Markdown: file name newsletter-rd-<期別>.md and the text in the editor", async ({ page }, testInfo) => {
  const errors = collectPageErrors(page);
  const seeded = await openRd(page);
  const date = await issueDate(page);
  const [download] = await Promise.all([
    page.waitForEvent("download"),
    page.getByRole("button", { name: "下載 Markdown" }).click(),
  ]);
  expect(download.suggestedFilename()).toBe(`newsletter-rd-${date}.md`);
  const saved = testInfo.outputPath(download.suggestedFilename());
  await download.saveAs(saved);
  expect(readFileSync(saved, "utf8")).toBe(seeded);
  expect(errors).toEqual([]);
});

test("重新產生這份: the server has no AI key, so the screen shows the 501 message and the newsletter stays", async ({ page }) => {
  const errors = collectPageErrors(page);
  const seeded = await openRd(page);
  await page.getByRole("button", { name: "重新產生這份" }).click(); // nothing edited: no confirm bar
  const alert = page.getByTestId("gen-status").getByRole("alert");
  await expect(alert).toContainText(NO_KEY);
  await expect(alert).toContainText("研發");
  // nothing was overwritten
  await expect(page.getByLabel("編輯內容")).toHaveValue(seeded);
  await expect(page.getByTestId("newsletter-preview").getByText("<b>x</b>")).toBeVisible();
  await expect(page.getByRole("button", { name: "重新產生這份" })).toBeEnabled();
  expect(errors).toEqual([]);
});
