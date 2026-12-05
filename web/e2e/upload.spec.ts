/**
 * s20 上傳頁 (/upload) against the real backend and the test database. The backend runs with MIR_FAKE_AI=1
 * (playwright.config.ts): the whole pipeline runs, the AI answers are canned, Claude is never called.
 * Scenario ids U-xx are from docs/features/s20_upload.feature.
 *
 * What this spec adds to the shared test database is taken away again in afterAll (tests/e2e_seed.py purge-uploads),
 * so the other specs and the second browser see the seeded data. The fixture files are made at test time
 * (tests/e2e_seed.py fixtures) with a nonce per browser, so a second run is never refused as a duplicate.
 *
 * The page elements this spec relies on: labels 檔案 / 標題 / 發布單位 / 發布日期 / 授權範圍 / SharePoint 連結, the checkbox
 * 確認不是 Confidential, the button 上傳, the heading 最近上傳 and data-testid="upload-row" (same as the unit tests).
 */
import { execFileSync } from "node:child_process";
import { readFileSync } from "node:fs";
import path from "node:path";
import { expect, test, type Page } from "@playwright/test";
import { collectPageErrors, login, seed } from "./helpers";

const ROOT = process.env.MIR_ROOT ?? path.resolve(process.cwd(), "..");
const PUBLISHED = "2026-10-01";
const LICENSE = "僅限公司內部閱讀，不得轉寄給外部";
const SHAREPOINT = "https://contoso.sharepoint.com/sites/research/e2e-report.pptx";
const DONE_TIMEOUT = 90_000;

type Kind = "pdf" | "pptx" | "docx" | "xlsx";

function runSeed(args: string[]): string {
  return execFileSync(process.env.MIR_PYTHON ?? "python", [path.join(ROOT, "tests", "e2e_seed.py"), ...args], {
    cwd: ROOT,
    encoding: "utf8",
    env: { ...process.env, PYTHONPATH: path.join(ROOT, "src"), PYTHONIOENCODING: "utf-8" },
  }).trim();
}

let files: Record<Kind, string>;
let nonce = "";
let activityMarker = 0;
const titleOf = (kind: Kind) => `E2E 上傳 ${kind} ${nonce}`;

// One worker, file order: U-03, U-04 and U-34 look at what the U-01 tests uploaded (a failed U-01 makes them fail too).
test.beforeAll(async ({}, testInfo) => {
  nonce = `${testInfo.project.name}${Date.now()}`;
  activityMarker = Number(runSeed(["max-activity-id", "--db", seed.db]));
  files = JSON.parse(runSeed(["fixtures", "--dir", seed.dir, "--nonce", nonce])) as Record<Kind, string>;
});

test.afterAll(() => {
  runSeed(["purge-uploads", "--db", seed.db, "--after-activity", String(activityMarker)]);
});

async function openUpload(page: Page): Promise<void> {
  await page.goto("/upload");
  await login(page);
  await expect(page).toHaveURL(/\/upload$/);
  await expect(page.getByRole("heading", { name: "上傳", exact: true })).toBeVisible();
}

const submitButton = (page: Page) => page.getByRole("button", { name: "上傳", exact: true });
const confirmBox = (page: Page) => page.getByRole("checkbox", { name: /確認不是 Confidential/ });

interface FormValues {
  file?: string;
  title?: string;
  publisher?: string;
  published?: string;
  license?: string;
  sharepoint?: string;
}

async function fillForm(page: Page, v: FormValues): Promise<void> {
  if (v.file) await page.getByLabel(/^檔案/).setInputFiles(v.file);
  if (v.title !== undefined) await page.getByLabel(/^標題/).fill(v.title);
  if (v.publisher !== undefined) await page.getByLabel(/^發布單位/).fill(v.publisher);
  if (v.published !== undefined) await page.getByLabel(/^發布日期/).fill(v.published);
  if (v.license !== undefined) await page.getByLabel(/^授權範圍/).fill(v.license);
  if (v.sharepoint) await page.getByLabel(/^SharePoint 連結/).fill(v.sharepoint);
}

const fullForm = (kind: Kind, extra: FormValues = {}): FormValues => ({
  file: files[kind],
  title: titleOf(kind),
  publisher: "Example Research",
  published: PUBLISHED,
  license: LICENSE,
  ...extra,
});

/** Upload one file through the page and wait until the list says 完成. Returns the list row. */
async function uploadThroughPage(page: Page, kind: Kind, extra: FormValues = {}) {
  await fillForm(page, fullForm(kind, extra));
  await confirmBox(page).check();
  await expect(submitButton(page)).toBeEnabled();
  await submitButton(page).click();
  const row = page.getByTestId("upload-row").filter({ hasText: titleOf(kind) });
  // the first look can already be 完成 on a fast machine; 處理中 is checked deterministically in the unit tests
  await expect(row).toContainText(/處理中|完成/);
  await expect(row).toContainText("完成", { timeout: DONE_TIMEOUT });
  return row;
}

/** The upload through the API, around the page: same headers the page sends. */
async function postRaw(page: Page, baseURL: string | undefined, fields: Record<string, string>, kind: Kind | null) {
  const multipart: Record<string, string | { name: string; mimeType: string; buffer: Buffer }> = { ...fields };
  if (kind) {
    multipart.file = { name: path.basename(files[kind]), mimeType: "application/octet-stream", buffer: readFileSync(files[kind]) };
  }
  return page.request.post("/api/uploads", {
    headers: { "X-MIR-Request": "1", Origin: new URL(baseURL ?? "http://127.0.0.1:5174").origin },
    multipart,
  });
}

const goodFields = (kind: Kind): Record<string, string> => ({
  title: titleOf(kind),
  publisher: "Example Research",
  published_at: PUBLISHED,
  license_scope: LICENSE,
  confirm_not_confidential: "true",
});

test.use({ actionTimeout: 15_000 });

test("U-39 the menu item 上傳 is a link that opens the upload page (no 尚未開放)", async ({ page }) => {
  const errors = collectPageErrors(page);
  await page.goto("/activity");
  await login(page);
  const menu = page.getByRole("navigation", { name: "主選單" });
  await expect(menu.getByRole("link", { name: "上傳" })).toBeVisible();
  await expect(page.getByText("尚未開放")).toHaveCount(0);
  await menu.getByRole("link", { name: "上傳" }).click();
  await expect(page).toHaveURL(/\/upload$/);
  await expect(page.getByRole("heading", { name: "最近上傳" })).toBeVisible();
  expect(errors).toEqual([]);
});

test("U-12 the 上傳 button is disabled until 確認不是 Confidential is checked; the API refuses without it too", async ({
  page,
  baseURL,
}) => {
  const errors = collectPageErrors(page);
  await openUpload(page);
  await fillForm(page, fullForm("pdf"));
  await expect(confirmBox(page)).not.toBeChecked();
  await expect(submitButton(page)).toBeDisabled();
  await confirmBox(page).check();
  await expect(submitButton(page)).toBeEnabled();
  await confirmBox(page).uncheck();
  await expect(submitButton(page)).toBeDisabled();

  // around the page: no confirm field, and a wrong value
  const withoutConfirm = goodFields("pdf");
  delete withoutConfirm.confirm_not_confidential;
  const missing = await postRaw(page, baseURL, withoutConfirm, "pdf");
  expect(missing.status()).toBe(422);
  expect((await missing.json()).code).toBe("not_confirmed");
  const wrong = await postRaw(page, baseURL, { ...goodFields("pdf"), confirm_not_confidential: "false" }, "pdf");
  expect(wrong.status()).toBe(422);
  expect((await wrong.json()).code).toBe("not_confirmed");
  await page.reload();
  await expect(page.getByTestId("upload-row").filter({ hasText: titleOf("pdf") })).toHaveCount(0);
  expect(errors).toEqual([]);
});

test("U-14 a missing 標題 / 發布單位 / 發布日期 / 授權範圍 / 檔案: the page points at it and nothing is sent; the API refuses too", async ({
  page,
  baseURL,
}) => {
  await openUpload(page);
  const labels: [string, keyof FormValues][] = [
    ["檔案", "file"],
    ["標題", "title"],
    ["發布單位", "publisher"],
    ["發布日期", "published"],
    ["授權範圍", "license"],
  ];
  let posts = 0;
  page.on("request", (req) => {
    if (req.method() === "POST" && req.url().endsWith("/api/uploads")) posts += 1;
  });
  for (const [label, key] of labels) {
    await page.reload();
    const values = fullForm("pdf");
    delete values[key];
    await fillForm(page, values);
    await confirmBox(page).check();
    await submitButton(page).click();
    await expect(page.getByRole("alert").filter({ hasText: label }).first()).toBeVisible();
  }
  expect(posts).toBe(0);

  // around the page
  for (const field of ["title", "publisher", "published_at", "license_scope"]) {
    const fields = goodFields("pdf");
    delete fields[field];
    const res = await postRaw(page, baseURL, fields, "pdf");
    expect(res.status(), field).toBe(422);
    expect((await res.json()).code, field).toBe("missing_field");
  }
  const noFile = await postRaw(page, baseURL, goodFields("pdf"), null);
  expect(noFile.status()).toBe(422);
  expect((await noFile.json()).code).toBe("missing_field");
});

const KINDS: Kind[] = ["pdf", "pptx", "docx", "xlsx"];

for (const kind of KINDS) {
  test(`U-01 ${kind}: upload → 處理中 → 完成 → in 挑選與歸類 as 內部購買，僅限內部使用 / Internal Insight`, async ({ page }) => {
    test.setTimeout(180_000);
    const errors = collectPageErrors(page);
    await openUpload(page);
    // the pptx carries a SharePoint link (U-04 below); the others do not (U-03)
    const row = await uploadThroughPage(page, kind, kind === "pptx" ? { sharepoint: SHAREPOINT } : {});
    await expect(row.getByRole("link", { name: titleOf(kind) })).toHaveAttribute("href", /\/reports\/\d+$/);

    // 挑選與歸類: library Internal Insight, the label, and no other filter hides it (relevance=any: AI may say 低, D3)
    await page.goto("/curate?library=Internal%20Insight&relevance=any");
    const curateRow = page.getByTestId("curate-row").filter({ hasText: titleOf(kind) });
    await expect(curateRow).toBeVisible();
    await expect(curateRow).toContainText("內部購買，僅限內部使用");
    // 「自動（Internal Insight）」or a manual 「Internal Insight」 (s21 shows the automatic one; user 2026-12-05)
    await expect(curateRow.getByLabel("文件庫").locator("option:checked")).toHaveText(/Internal Insight/);
    await expect(curateRow.getByLabel("文件庫").locator("option", { hasText: "Public source" })).toHaveCount(0);
    expect(errors).toEqual([]);
  });
}

test("U-03 detail page of an upload without a SharePoint link: 來源類型 內部購買, 授權範圍, 內部購買（無公開連結）", async ({ page }) => {
  await openUpload(page);
  await page.getByTestId("upload-row").filter({ hasText: titleOf("pdf") }).getByRole("link", { name: titleOf("pdf") }).click();
  await expect(page).toHaveURL(/\/reports\/\d+$/);
  await expect(page.getByRole("heading", { name: titleOf("pdf") })).toBeVisible();
  const sourceType = page.locator("dl > div").filter({ has: page.getByText("來源類型", { exact: true }) });
  await expect(sourceType).toContainText("內部購買");
  await expect(page.locator("dl > div").filter({ has: page.getByText("授權範圍", { exact: true }) })).toContainText(LICENSE);
  const link = page.locator("dl > div").filter({ has: page.getByText("原文連結", { exact: true }) });
  await expect(link).toContainText("內部購買（無公開連結）");
  await expect(link.getByRole("link")).toHaveCount(0);
  await expect(page.getByText("upload://")).toHaveCount(0);
});

test("U-04 detail page of an upload with a SharePoint link: the 原文連結 is that link", async ({ page }) => {
  await openUpload(page);
  await page.getByTestId("upload-row").filter({ hasText: titleOf("pptx") }).getByRole("link", { name: titleOf("pptx") }).click();
  await expect(page).toHaveURL(/\/reports\/\d+$/);
  const link = page.locator("dl > div").filter({ has: page.getByText("原文連結", { exact: true }) }).getByRole("link");
  await expect(link).toHaveAttribute("href", SHAREPOINT);
  await expect(link).toHaveAttribute("target", "_blank");
  await expect(link).toHaveAttribute("rel", "noopener noreferrer");
});

test("U-34 the 上傳 page lists the recent uploads: title, time, 完成, each linking to its report", async ({ page }) => {
  const errors = collectPageErrors(page);
  await openUpload(page);
  await expect(page.getByRole("heading", { name: "最近上傳" })).toBeVisible();
  for (const kind of KINDS) {
    const row = page.getByTestId("upload-row").filter({ hasText: titleOf(kind) });
    await expect(row).toHaveCount(1);
    await expect(row).toContainText("完成");
    await expect(row).toContainText(/\d{4}-\d{2}-\d{2} \d{2}:\d{2}/);
    await expect(row.getByRole("link", { name: titleOf(kind) })).toHaveAttribute("href", /\/reports\/\d+$/);
  }
  // a reload keeps the list (it comes from the server, not from the page)
  await page.reload();
  await expect(page.getByTestId("upload-row").filter({ hasText: titleOf("docx") })).toContainText("完成");
  expect(errors).toEqual([]);
});
