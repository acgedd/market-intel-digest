/**
 * Full report part C (docs/features/full_report.feature): reports that ask for personal data. The client downloads
 * the PDF by hand and uploads it to the SAME report. Against the real backend and the test database; the backend runs
 * with MIR_FAKE_AI=1 (playwright.config.ts), so the summary written from the uploaded PDF is the canned one and
 * no AI model is ever called.
 * The seed has no such reports, so this spec adds three before its tests and takes them away again afterwards
 * (tests/e2e_seed.py add-full-report-c-rows and remove-full-report-c-rows, which also removes the PDFs uploaded here),
 * so the counts and the order the other specs check stay the same:
 *   121 asks for personal data, form fields recognized      (a PDF is uploaded to this one: FG-10, FG-11, FG-12)
 *   122 asks for personal data, no field recognized         (a refused upload is tried on this one: FG-15)
 *   123 asks for personal data, form fields recognized      (marked 不下載 and taken back: FG-09)
 * All three are 相關度 高 and have no PDF, so the count row says 待下載 3.
 * One worker, file order: the tests after FG-10 look at what it uploaded.
 * Elements this spec relies on: count-download; on a card (data-testid="curate-row") download-pending-chip,
 * skip-download-chip, skip-download-toggle; on the detail page personal-data, form-page-link, form-fields,
 * report-pdf-upload, report-pdf-file, report-pdf-submit, report-pdf-processing, report-pdf-upload-error,
 * registration-chip, and from part B detail-summary-source, report-pdf, pdf-open, pdf-download.
 */
import { execFileSync } from "node:child_process";
import { createHash } from "node:crypto";
import { copyFileSync, readFileSync } from "node:fs";
import path from "node:path";
import { expect, test, type Page } from "@playwright/test";
import { collectPageErrors, login, seed } from "./helpers";

const UPLOAD_ID = 121;
const NO_FIELDS_ID = 122;
const SKIP_ID = 123;
const WAITING = 3;
const DONE_TIMEOUT = 90_000;
const FAKE_SUMMARY = "這是測試用假 AI 產生的摘要";
const PLAIN_TITLE = "E2E 01 工業交換器市場規模報告"; // a report of the seed without a type

interface Added {
  ids: number[];
  titles: Record<string, string>;
  form_pages: Record<string, string>;
  form_fields: Record<string, string[]>;
}

const ROOT = process.env.MIR_ROOT ?? path.resolve(process.cwd(), "..");

function runSeed(args: string[]): string {
  return execFileSync(process.env.MIR_PYTHON ?? "python", [path.join(ROOT, "tests", "e2e_seed.py"), ...args], {
    cwd: ROOT,
    encoding: "utf8",
    env: { ...process.env, PYTHONPATH: path.join(ROOT, "src"), PYTHONIOENCODING: "utf-8" },
  }).trim();
}

let activityMarker = 0;
let added: Added;
/** A small real PDF with unique text (per browser and run), and the same kind of file under a name that says Confidential. */
let goodPdf = "";
let confidentialPdf = "";

const titleOf = (id: number) => added.titles[String(id)];

test.beforeAll(async ({}, testInfo) => {
  const nonce = `fg${testInfo.project.name}${Date.now()}`;
  activityMarker = Number(runSeed(["max-activity-id", "--db", seed.db]));
  const out = runSeed(["add-full-report-c-rows", "--db", seed.db]);
  added = JSON.parse(out.split(/\r?\n/).pop() ?? "{}") as Added;
  goodPdf = (JSON.parse(runSeed(["fixtures", "--dir", seed.dir, "--nonce", nonce])) as { pdf: string }).pdf;
  const other = (JSON.parse(runSeed(["fixtures", "--dir", seed.dir, "--nonce", `${nonce}c`])) as { pdf: string }).pdf;
  confidentialPdf = path.join(path.dirname(other), `Confidential-${nonce}.pdf`);
  copyFileSync(other, confidentialPdf);
});

test.afterAll(() => {
  runSeed(["remove-full-report-c-rows", "--db", seed.db, "--pdf-dir", seed.pdf_dir, "--after-activity", String(activityMarker)]);
});

test.use({ actionTimeout: 15_000 });

async function openCurate(page: Page, query = ""): Promise<void> {
  await page.goto(`/curate${query}`);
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
const downloadCount = (page: Page) => page.getByTestId("count-download");
const countIs = (n: number) => new RegExp(`^\\s*待下載\\s*${n}\\s*$`);
const sha256 = (data: Buffer) => createHash("sha256").update(data).digest("hex");

/** The number the count row shows now. */
async function waitingNow(page: Page): Promise<number> {
  await expect(downloadCount(page)).toHaveText(/待下載\s*\d+/);
  return Number(/(\d+)/.exec((await downloadCount(page).textContent()) ?? "")?.[1]);
}

/** Every report the list API knows, hidden ones and every relevance level included. */
async function totalReports(page: Page): Promise<number> {
  const res = await page.request.get("/api/curation/reports?page_size=1&include_hidden=true");
  expect(res.status()).toBe(200);
  return ((await res.json()) as { total: number }).total;
}

/** The upload through the API, around the page: the same headers the page sends. */
async function postPdf(page: Page, baseURL: string | undefined, id: number, file: string, headers: Record<string, string> = { "X-MIR-Request": "1" }) {
  return page.request.post(`/api/reports/${id}/report-pdf`, {
    headers: { ...headers, Origin: new URL(baseURL ?? "http://127.0.0.1:5174").origin },
    multipart: { file: { name: path.basename(file), mimeType: "application/pdf", buffer: readFileSync(file) } },
  });
}

test("FG-06 the count row says 待下載 3 and each waiting report has the chips 需提供個人資料, 待下載 and 僅網頁介紹", async ({ page }) => {
  const errors = collectPageErrors(page);
  await openCurate(page);
  await expect(downloadCount(page)).toHaveText(countIs(WAITING));
  // after 已採用, same look as the other numbers (a button, nothing coloured)
  const classOf = (testId: string) => page.getByTestId(testId).evaluate((el) => el.className);
  expect(await classOf("count-download")).toBe(await classOf("count-adopted"));
  for (const id of added.ids) {
    const card = rowOf(page, titleOf(id));
    await expect(card).toHaveCount(1);
    await expect(card.getByTestId("report-access-chip")).toHaveText("需提供個人資料");
    await expect(card.getByTestId("download-pending-chip")).toHaveText("待下載");
    await expect(card.getByTestId("summary-source-chip")).toHaveText("僅網頁介紹");
    await expect(card.getByTestId("skip-download-chip")).toHaveCount(0);
  }
  // a report of the seed is not waiting for anything
  await expect(rowOf(page, PLAIN_TITLE).getByTestId("download-pending-chip")).toHaveCount(0);
  await expect(page.getByTestId("download-pending-chip")).toHaveCount(WAITING);
  expect(errors).toEqual([]);
});

test("FG-08 clicking 待下載 shows only the waiting reports, and the address keeps the filter", async ({ page }) => {
  const errors = collectPageErrors(page);
  await openCurate(page, "?relevance=any&decision=undecided");
  await expect(downloadCount(page)).toHaveText(countIs(WAITING));
  await downloadCount(page).click();
  await expect(page).toHaveURL(/\/curate\?download=pending$/);
  await expect(page.getByTestId("curate-total")).toHaveText(`共 ${WAITING} 篇，第 1 / 1 頁`);
  await expect(page.getByTestId("curate-row")).toHaveCount(WAITING);
  for (const id of added.ids) await expect(rowOf(page, titleOf(id))).toHaveCount(1);
  await expect(rowOf(page, PLAIN_TITLE)).toHaveCount(0);

  // the address remembers it: a reload shows the same list
  await page.reload();
  await expect(page).toHaveURL(/\/curate\?download=pending$/);
  await expect(page.getByTestId("curate-total")).toHaveText(`共 ${WAITING} 篇，第 1 / 1 頁`);
  await expect(page.getByTestId("curate-row")).toHaveCount(WAITING);

  // around the page: only `pending` is a value of the filter
  const bad = await page.request.get("/api/curation/reports?download=all");
  expect(bad.status()).toBe(422);
  expect(errors).toEqual([]);
});

test("FG-09 不下載 on a card takes the report out of 待下載, and a second click takes it back", async ({ page }) => {
  const errors = collectPageErrors(page);
  await openCurate(page);
  await expect(downloadCount(page)).toHaveText(countIs(WAITING));
  const card = rowOf(page, titleOf(SKIP_ID));
  const toggle = card.getByTestId("skip-download-toggle");
  await expect(toggle).toHaveText("不下載");
  await expect(toggle).toHaveAttribute("aria-pressed", "false");

  await toggle.click();
  await expect(toggle).toHaveAttribute("aria-pressed", "true");
  await expect(page.getByTestId("toast")).toHaveCount(1); // the success notice (it leaves after 3 seconds)
  await expect(card.getByTestId("skip-download-chip")).toHaveText("不下載");
  await expect(card.getByTestId("download-pending-chip")).toHaveCount(0);
  await expect(downloadCount(page)).toHaveText(countIs(WAITING - 1));
  // the server remembers it, and the filter no longer lists it
  await page.goto("/curate?download=pending");
  await expect(page.getByTestId("curate-total")).toHaveText(`共 ${WAITING - 1} 篇，第 1 / 1 頁`);
  await expect(rowOf(page, titleOf(SKIP_ID))).toHaveCount(0);
  // the change is in the report's history
  await page.goto(`/reports/${SKIP_ID}`);
  await expect(page.getByRole("heading", { name: titleOf(SKIP_ID) })).toBeVisible();
  await page.getByTestId("curation-history").locator("summary").click();
  await expect(page.getByTestId("history-row")).toHaveCount(1);

  // take it back
  await page.goto("/curate");
  const again = rowOf(page, titleOf(SKIP_ID)).getByTestId("skip-download-toggle");
  await expect(again).toHaveAttribute("aria-pressed", "true");
  await again.click();
  await expect(again).toHaveAttribute("aria-pressed", "false");
  await expect(rowOf(page, titleOf(SKIP_ID)).getByTestId("download-pending-chip")).toHaveText("待下載");
  await expect(rowOf(page, titleOf(SKIP_ID)).getByTestId("skip-download-chip")).toHaveCount(0);
  await expect(downloadCount(page)).toHaveText(countIs(WAITING));
  expect(errors).toEqual([]);
});

test("FG-03 the detail page shows the notice, the application page and the fields the form asks for", async ({ page }) => {
  const errors = collectPageErrors(page);
  await openDetail(page, UPLOAD_ID, titleOf(UPLOAD_ID));
  const block = page.getByTestId("personal-data");
  await expect(block).toBeVisible();
  await expect(block).toContainText("這份報告要填個人資料才能取得。系統不會代填或送出表單。");
  const link = block.getByTestId("form-page-link");
  await expect(link).toHaveText("申請頁");
  await expect(link).toHaveAttribute("href", added.form_pages[String(UPLOAD_ID)]);
  await expect(link).toHaveAttribute("target", "_blank");
  await expect(block.getByTestId("form-fields")).toHaveText(`要求填寫：${added.form_fields[String(UPLOAD_ID)].join("、")}`);
  await expect(page.getByText("FG Example Research")).toBeVisible();
  await expect(page.getByTestId("detail-report-access")).toHaveText("需提供個人資料");
  await expect(page.getByTestId("detail-summary-source")).toHaveText("僅網頁介紹");
  // nothing was uploaded yet
  await expect(page.getByTestId("report-pdf")).toHaveCount(0);
  await expect(page.getByTestId("registration-chip")).toHaveCount(0);
  await expect(page.getByTestId("report-pdf-submit")).toBeDisabled();
  expect(errors).toEqual([]);
});

test("FG-04 a form whose fields were not recognized says so, and the application page link is still there", async ({ page }) => {
  const errors = collectPageErrors(page);
  await openDetail(page, NO_FIELDS_ID, titleOf(NO_FIELDS_ID));
  const block = page.getByTestId("personal-data");
  await expect(block.getByTestId("form-fields")).toHaveText("無法辨識要求填寫的欄位");
  await expect(block.getByTestId("form-page-link")).toHaveAttribute("href", added.form_pages[String(NO_FIELDS_ID)]);
  expect(errors).toEqual([]);
});

test("FG-10 uploading the PDF on the detail page: 處理中, then the summary from the whole PDF, in the same report", async ({ page }) => {
  test.setTimeout(180_000);
  const errors = collectPageErrors(page);
  await openCurate(page);
  const waitingBefore = await waitingNow(page);
  const totalBefore = await totalReports(page);

  await page.goto(`/reports/${UPLOAD_ID}`);
  await expect(page.getByRole("heading", { name: titleOf(UPLOAD_ID) })).toBeVisible();
  await expect(page.getByTestId("detail-summary-source")).toHaveText("僅網頁介紹");
  const upload = page.getByTestId("report-pdf-upload");
  await expect(upload.getByRole("heading", { name: "上傳完整報告 PDF" })).toBeVisible();
  await upload.getByTestId("report-pdf-file").setInputFiles(goodPdf);
  await expect(upload.getByTestId("report-pdf-submit")).toBeEnabled();
  await upload.getByTestId("report-pdf-submit").click();

  // the first look can already be the finished state on a fast machine; 處理中… is checked step by step in the unit tests
  await expect(page.getByTestId("report-pdf-processing").or(page.getByTestId("registration-chip")).first()).toBeVisible();
  // the page updates by itself (no reload here)
  await expect(page.getByTestId("detail-summary-source")).toHaveText("全文", { timeout: DONE_TIMEOUT });
  await expect(page.getByTestId("report-pdf-processing")).toHaveCount(0);
  await expect(page.getByTestId("report-pdf-upload-error")).toHaveCount(0);
  await expect(page.getByText(FAKE_SUMMARY).first()).toBeVisible();
  await expect(page.getByRole("heading", { name: titleOf(UPLOAD_ID) })).toBeVisible();
  await expect(page).toHaveURL(new RegExp(`/reports/${UPLOAD_ID}$`));

  // still the same report: nothing was added, and it is not waiting any more
  expect(await totalReports(page)).toBe(totalBefore);
  const state = (await (await page.request.get(`/api/reports/${UPLOAD_ID}`)).json()) as Record<string, unknown>;
  expect(state.report_upload_status).toBe("done");
  expect(state.download_pending).toBe(false);
  expect(state.summary_source).toBe("report_pdf");
  await page.goto("/curate");
  await expect(downloadCount(page)).toHaveText(countIs(waitingBefore - 1));
  const card = rowOf(page, titleOf(UPLOAD_ID));
  await expect(card).toHaveCount(1);
  await expect(card.getByTestId("summary-source-chip")).toHaveText("全文");
  await expect(card.getByTestId("download-pending-chip")).toHaveCount(0);
  await expect(card.getByTestId("skip-download-toggle")).toHaveCount(0);
  expect(errors).toEqual([]);
});

test("FG-11 the report is still a public-source report and is marked 註冊取得", async ({ page }) => {
  const errors = collectPageErrors(page);
  await openDetail(page, UPLOAD_ID, titleOf(UPLOAD_ID));
  await expect(page.getByTestId("registration-chip")).toHaveText("註冊取得");
  await expect(page.getByText("來源類型", { exact: true })).toHaveCount(0);
  await expect(page.getByText("內部購買")).toHaveCount(0);
  const original = `https://fg-example.com/e2e/${UPLOAD_ID}`;
  await expect(page.getByRole("link", { name: original })).toHaveAttribute("href", original);
  await expect(page.getByTestId("detail-report-access")).toHaveText("需提供個人資料");
  const state = (await (await page.request.get(`/api/reports/${UPLOAD_ID}`)).json()) as Record<string, unknown>;
  expect(state.registration_obtained).toBe(true);
  expect(state.source_type ?? null).not.toBe("upload");
  expect(state.library).toBe("Public source");
  expect(state.category).toBe("Market Trend");

  // 挑選與歸類: the library is still Public source, and it is not listed under Internal Insight
  await page.goto("/curate");
  const card = rowOf(page, titleOf(UPLOAD_ID));
  await expect(card.getByLabel("文件庫").locator("option:checked")).toHaveText(/Public source/);
  await expect(card).not.toContainText("內部購買");
  await page.goto("/curate?library=Internal%20Insight&relevance=any");
  // the list has loaded: its total, or the empty-list line when the seed has no Internal Insight report
  await expect(page.getByTestId("curate-total").or(page.getByText("沒有符合條件的報告"))).toBeVisible();
  await expect(rowOf(page, titleOf(UPLOAD_ID))).toHaveCount(0);
  expect(errors).toEqual([]);
});

test("FG-12 the uploaded PDF can be opened and downloaded from the detail page", async ({ page }) => {
  const errors = collectPageErrors(page);
  await openDetail(page, UPLOAD_ID, titleOf(UPLOAD_ID));
  const block = page.getByTestId("report-pdf");
  await expect(block).toBeVisible();
  const pdfPath = `/api/reports/${UPLOAD_ID}/pdf`;
  await expect(block.getByTestId("pdf-open")).toHaveText("新分頁開啟");
  await expect(block.getByTestId("pdf-open")).toHaveAttribute("href", pdfPath);
  await expect(block.getByTestId("pdf-download")).toHaveText("下載");
  await expect(block.getByTestId("pdf-download")).toHaveAttribute("href", `${pdfPath}?download=1`);
  // the file behind the links is the one that was uploaded
  const shown = await page.request.get(pdfPath);
  expect(shown.status()).toBe(200);
  expect(shown.headers()["content-type"]).toMatch(/^application\/pdf\b/);
  expect(sha256(await shown.body())).toBe(sha256(readFileSync(goodPdf)));
  const saved = await page.request.get(`${pdfPath}?download=1`);
  expect(saved.status()).toBe(200);
  expect(saved.headers()["content-disposition"]).toMatch(/^attachment\b/);
  expect(errors).toEqual([]);
});

test("FG-15 a PDF whose file name says Confidential is refused with a visible reason, and nothing is saved", async ({ page }) => {
  const errors = collectPageErrors(page);
  await openDetail(page, NO_FIELDS_ID, titleOf(NO_FIELDS_ID));
  const upload = page.getByTestId("report-pdf-upload");
  await upload.getByTestId("report-pdf-file").setInputFiles(confidentialPdf);
  await upload.getByTestId("report-pdf-submit").click();
  const alert = page.getByTestId("report-pdf-upload-error");
  await expect(alert).toBeVisible();
  await expect(alert).toContainText(/機密|Confidential/);
  await expect(page.getByTestId("report-pdf-processing")).toHaveCount(0);
  await expect(page.getByTestId("toast")).toHaveCount(0);

  // nothing about the report changed, also after a reload
  await page.reload();
  await expect(page.getByRole("heading", { name: titleOf(NO_FIELDS_ID) })).toBeVisible();
  await expect(page.getByTestId("detail-summary-source")).toHaveText("僅網頁介紹");
  await expect(page.getByTestId("report-pdf")).toHaveCount(0);
  await expect(page.getByTestId("registration-chip")).toHaveCount(0);
  await expect(page.getByTestId("report-pdf-upload-error")).toHaveCount(0);
  const noPdf = await page.request.get(`/api/reports/${NO_FIELDS_ID}/pdf`);
  expect(noPdf.status()).toBe(404);
  const state = (await (await page.request.get(`/api/reports/${NO_FIELDS_ID}`)).json()) as Record<string, unknown>;
  expect(state.download_pending).toBe(true);
  expect(state.report_upload_status ?? null).toBeNull();
  expect(errors).toEqual([]);
});

test("FG-20 a report that is not a Full Report has no upload block, and the address refuses it too", async ({ page, baseURL }) => {
  const errors = collectPageErrors(page);
  await openCurate(page);
  await rowOf(page, PLAIN_TITLE).getByRole("link", { name: PLAIN_TITLE }).click();
  await expect(page.getByRole("heading", { name: PLAIN_TITLE })).toBeVisible();
  await expect(page.getByTestId("report-pdf-upload")).toHaveCount(0);
  await expect(page.getByTestId("report-pdf-file")).toHaveCount(0);
  await expect(page.getByTestId("personal-data")).toHaveCount(0);
  const id = Number(/\/reports\/(\d+)$/.exec(page.url())?.[1]);
  const res = await postPdf(page, baseURL, id, goodPdf);
  expect(res.status()).toBe(422);
  expect(((await res.json()) as { code?: string }).code).toBe("report_pdf.not_full_report");
  expect(errors).toEqual([]);
});

test("FG-24 without a login, or without the header of the site's own requests, the upload address refuses", async ({ page, request, baseURL }) => {
  const origin = new URL(baseURL ?? "http://127.0.0.1:5174").origin;
  const multipart = { file: { name: "report.pdf", mimeType: "application/pdf", buffer: readFileSync(goodPdf) } };
  const anonymous = await request.post(`/api/reports/${SKIP_ID}/report-pdf`, { headers: { "X-MIR-Request": "1", Origin: origin }, multipart });
  expect(anonymous.status()).toBe(401);

  await openCurate(page);
  const noHeader = await postPdf(page, baseURL, SKIP_ID, goodPdf, {});
  expect(noHeader.status()).toBe(403);
  const state = (await (await page.request.get(`/api/reports/${SKIP_ID}`)).json()) as Record<string, unknown>;
  expect(state.has_pdf).toBe(false);
  expect(state.report_upload_status ?? null).toBeNull();
});
