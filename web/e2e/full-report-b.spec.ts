/**
 * Full report part B (docs/features/full_report.feature): a free PDF that was downloaded and read in full, against the
 * real backend and the test database. FP-17 the 全文 label, FP-18 and FP-19 僅網頁介紹 and the reason of a failed
 * download, FP-23 opening and downloading the saved PDF, FP-24 the PDF needs a login.
 * The seed has no such reports, so this spec adds two before its tests and takes them away again afterwards
 * (tests/e2e_seed.py add-full-report-b-rows and remove-full-report-b-rows), so the counts and the order the other
 * specs check stay the same:
 *   111 a Full Report with a saved PDF of three pages (the file is in the run's MIR_PDF_DIR), summary from the PDF
 *   112 a Full Report whose download failed (HTTP 404), summary from the web page
 * Both are 相關度 高, so the default view shows them.
 * Elements this spec relies on: on a card (data-testid="curate-row") summary-source-chip and report-access-chip; on
 * the detail page detail-summary-source, report-pdf, pdf-open, pdf-download, access-evidence, report-error.
 */
import { execFileSync } from "node:child_process";
import { createHash } from "node:crypto";
import { readFileSync } from "node:fs";
import path from "node:path";
import { expect, test, type Page } from "@playwright/test";
import { collectPageErrors, login, seed } from "./helpers";

const PDF_ID = 111;
const FAILED_ID = 112;
const T_PDF = "E2E FP 111 已存 PDF 的完整報告";
const T_FAILED = "E2E FP 112 下載失敗的完整報告";
const FAILED_URL = `https://fp-example.com/e2e/${FAILED_ID}`;
const FAILED_REASON = "HTTP 404：https://fp-example.com/files/e2e-report-112.pdf";
const PDF_PATH = `/api/reports/${PDF_ID}/pdf`;

interface Added {
  pdf_id: number;
  failed_id: number;
  pdf_sha256: string;
  pdf_bytes: number;
  pdf_pages: number;
}

let activityMarker = 0;
let added: Added;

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
  const out = runSeed(["add-full-report-b-rows", "--db", seed.db, "--pdf-dir", seed.pdf_dir]);
  added = JSON.parse(out.split(/\r?\n/).pop() ?? "{}") as Added;
});

test.afterAll(() => {
  runSeed(["remove-full-report-b-rows", "--db", seed.db, "--pdf-dir", seed.pdf_dir, "--after-activity", String(activityMarker)]);
});

async function openCurate(page: Page): Promise<void> {
  await page.goto("/curate");
  await login(page);
  await expect(page).toHaveURL(/\/curate/);
  await expect(page.getByTestId("curate-total")).toBeVisible();
}

/** Log in, then open the detail page of one report and wait for its title. */
async function openDetail(page: Page, id: number, title: string): Promise<void> {
  await openCurate(page);
  await page.goto(`/reports/${id}`);
  await expect(page.getByRole("heading", { name: title })).toBeVisible();
}

const rowOf = (page: Page, title: string) => page.getByTestId("curate-row").filter({ hasText: title });
const sha256 = (data: Buffer) => createHash("sha256").update(data).digest("hex");

test("FP-17 a Full Report with a saved PDF says 全文 on its card and on its detail page", async ({ page }) => {
  const errors = collectPageErrors(page);
  await openCurate(page);
  const card = rowOf(page, T_PDF);
  await expect(card).toHaveCount(1);
  await expect(card.getByTestId("summary-source-chip")).toHaveText("全文");
  await expect(card.getByTestId("content-type-chip")).toHaveText("Full Report");
  await expect(card.getByTestId("report-access-chip")).toHaveText("免費下載");

  await card.getByRole("link", { name: T_PDF }).click();
  await expect(page).toHaveURL(new RegExp(`/reports/${PDF_ID}$`));
  await expect(page.getByRole("heading", { name: T_PDF })).toBeVisible();
  await expect(page.getByTestId("detail-summary-source")).toHaveText("全文");
  await expect(page.getByTestId("access-evidence")).toContainText("下載成功");
  await expect(page.getByTestId("report-error")).toHaveCount(0);
  expect(errors).toEqual([]);
});

test("FP-18 a Full Report without a PDF says 僅網頁介紹, and a report without a type has no such label", async ({ page }) => {
  const errors = collectPageErrors(page);
  await openCurate(page);
  const card = rowOf(page, T_FAILED);
  await expect(card).toHaveCount(1);
  await expect(card.getByTestId("summary-source-chip")).toHaveText("僅網頁介紹");
  // the reports of the seed have no type: they look as before
  const plain = rowOf(page, "E2E 01 工業交換器市場規模報告");
  await expect(plain).toHaveCount(1);
  await expect(plain.getByTestId("summary-source-chip")).toHaveCount(0);
  // exactly one card says 全文 (report 111) and one says 僅網頁介紹 (report 112)
  await expect(page.getByTestId("summary-source-chip")).toHaveCount(2);
  expect(errors).toEqual([]);
});

test("FP-19 a failed download shows 取得失敗, the reason and the original link, and never 全文", async ({ page }) => {
  const errors = collectPageErrors(page);
  await openCurate(page);
  const card = rowOf(page, T_FAILED);
  await expect(card.getByTestId("report-access-chip")).toHaveText("取得失敗");
  await expect(card.getByTestId("summary-source-chip")).not.toHaveText("全文");

  await card.getByRole("link", { name: T_FAILED }).click();
  await expect(page.getByRole("heading", { name: T_FAILED })).toBeVisible();
  const alert = page.getByTestId("report-error");
  await expect(alert).toBeVisible();
  await expect(alert).toContainText("取得失敗");
  await expect(alert).toContainText(FAILED_REASON);
  const original = page.getByRole("link", { name: FAILED_URL });
  await expect(original).toBeVisible();
  await expect(original).toHaveAttribute("href", FAILED_URL);
  await expect(page.getByTestId("detail-summary-source")).toHaveText("僅網頁介紹");
  await expect(page.getByTestId("report-pdf")).toHaveCount(0);
  await expect(page.getByTestId("pdf-open")).toHaveCount(0);
  await expect(page.getByTestId("pdf-download")).toHaveCount(0);
  expect(errors).toEqual([]);
});

test("FP-23 the detail page of a saved PDF has the page count and the two links, and both addresses answer with the file", async ({ page }) => {
  const errors = collectPageErrors(page);
  await openDetail(page, PDF_ID, T_PDF);
  const block = page.getByTestId("report-pdf");
  await expect(block).toBeVisible();
  await expect(block.getByRole("heading", { name: "完整報告 PDF" })).toBeVisible();
  await expect(block).toContainText(`${added.pdf_pages} 頁`);
  const open = block.getByTestId("pdf-open");
  const download = block.getByTestId("pdf-download");
  await expect(open).toHaveText("新分頁開啟");
  await expect(open).toHaveAttribute("href", PDF_PATH);
  await expect(open).toHaveAttribute("target", "_blank");
  await expect(download).toHaveText("下載");
  await expect(download).toHaveAttribute("href", `${PDF_PATH}?download=1`);

  // the address behind 新分頁開啟: the file, shown in the browser
  const shown = await page.request.get(PDF_PATH);
  expect(shown.status()).toBe(200);
  expect(shown.headers()["content-type"]).toMatch(/^application\/pdf\b/);
  expect(shown.headers()["content-disposition"]).toMatch(/^inline\b/);
  expect(shown.headers()["x-content-type-options"]).toBe("nosniff");
  expect(shown.headers()["cache-control"]).toContain("no-store");
  const body = await shown.body();
  expect(body.subarray(0, 5).toString("latin1")).toBe("%PDF-");
  expect(body.length).toBe(added.pdf_bytes);
  expect(sha256(body)).toBe(added.pdf_sha256);

  // the address behind 下載: the same file, saved
  const saved = await page.request.get(`${PDF_PATH}?download=1`);
  expect(saved.status()).toBe(200);
  expect(saved.headers()["content-type"]).toMatch(/^application\/pdf\b/);
  expect(saved.headers()["content-disposition"]).toMatch(/^attachment\b/);
  expect(sha256(await saved.body())).toBe(added.pdf_sha256);
  expect(errors).toEqual([]);
});

test("FP-23 新分頁開啟 opens a new tab and 下載 saves the PDF", async ({ page }, testInfo) => {
  await openDetail(page, PDF_ID, T_PDF);
  const block = page.getByTestId("report-pdf");

  const [file] = await Promise.all([page.waitForEvent("download"), block.getByTestId("pdf-download").click()]);
  expect(file.url()).toContain(`${PDF_PATH}?download=1`);
  expect(file.suggestedFilename()).toMatch(/\.pdf$/i);
  const target = testInfo.outputPath("saved-report.pdf");
  await file.saveAs(target);
  expect(sha256(readFileSync(target))).toBe(added.pdf_sha256);
  // the page is still the detail page (the link did not navigate away)
  await expect(page.getByRole("heading", { name: T_PDF })).toBeVisible();

  // A new tab opens. What it then does with a PDF differs by browser and headless mode (a viewer, or a download), so
  // only the new tab is checked here; the response behind the link is checked in the test above.
  const [popup] = await Promise.all([page.waitForEvent("popup"), block.getByTestId("pdf-open").click()]);
  expect(popup).toBeTruthy();
  await popup.close().catch(() => {});
  await expect(page).toHaveURL(new RegExp(`/reports/${PDF_ID}$`));
});

test("FP-24 without a login the PDF address answers 401", async ({ request }) => {
  for (const url of [PDF_PATH, `${PDF_PATH}?download=1`]) {
    const res = await request.get(url);
    expect(res.status(), url).toBe(401);
    expect(res.headers()["content-type"] ?? "").not.toContain("application/pdf");
  }
});

test("FP-24 with a login, a report without a PDF and a report that does not exist answer 404", async ({ page }) => {
  await openCurate(page);
  const noPdf = await page.request.get(`/api/reports/${FAILED_ID}/pdf`);
  expect(noPdf.status()).toBe(404);
  expect(((await noPdf.json()) as { code?: string }).code).toBe("report.pdf_not_found");
  const missing = await page.request.get("/api/reports/999999/pdf");
  expect(missing.status()).toBe(404);
  expect(((await missing.json()) as { code?: string }).code).toBe("report.not_found");
});
