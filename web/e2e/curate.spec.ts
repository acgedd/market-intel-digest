/**
 * 挑選與歸類 page (/curate) against the real backend and the test database, and the export zip (s21 acceptance:
 * 「下載的 zip 資料夾結構正確」). Reports 4 and 10 are put back to 未決定 and automatic classification after every
 * run (also a failed one), so the other specs and the other browser see the same data.
 */
import { expect, test, type Locator } from "@playwright/test";
import { collectPageErrors, listZip, login } from "./helpers";

const REPORTS = [4, 10];
const TITLE_4 = "E2E 04 展會回顧";
const TITLE_10 = "E2E 10 競爭者動態";

test.afterEach(async ({ page, baseURL }) => {
  // through the API (the page may be anywhere, even on the login page). Same headers as the page sends.
  const headers = { "X-MIR-Request": "1", Origin: new URL(baseURL ?? "http://127.0.0.1:5174").origin };
  for (const id of REPORTS) {
    for (const [path, data] of [
      ["decision", { decision: "undecided" }],
      ["classification", { library: null, category: null }],
    ] as const) {
      const res = await page.request.put(`/api/reports/${id}/${path}`, { headers, data });
      // 401: the test failed before login, so nothing was changed
      if (!res.ok() && res.status() !== 401) throw new Error(`clean-up ${id} ${path} failed: HTTP ${res.status()}`);
    }
  }
});

const adopt = (row: Locator) => row.getByRole("button", { name: "採用", exact: true });

test("adopt two reports, change one subfolder, reload, export: the zip has the right folders and rows", async ({
  page,
}, testInfo) => {
  const errors = collectPageErrors(page);
  await page.goto("/curate");
  await login(page);
  await expect(page).toHaveURL(/\/curate$/);

  const row4 = page.getByTestId("curate-row").filter({ hasText: TITLE_4 });
  const row10 = page.getByTestId("curate-row").filter({ hasText: TITLE_10 });
  await expect(row4).toBeVisible();
  await expect(row10).toBeVisible();
  // the number the button shows before we adopt anything (0 adopted: the button is disabled, still shows 0)
  const exportButton = page.getByRole("button", { name: /^匯出已採用的 \d+ 篇/ });
  await expect(exportButton).toBeVisible();
  const before = Number(/(\d+) 篇/.exec((await exportButton.textContent()) ?? "")?.[1]);
  expect(Number.isInteger(before)).toBe(true);

  await adopt(row4).click();
  await expect(adopt(row4)).toHaveAttribute("aria-pressed", "true");
  await adopt(row10).click();
  await expect(adopt(row10)).toHaveAttribute("aria-pressed", "true");
  await row10.getByRole("combobox", { name: "子資料夾" }).selectOption("Technology");
  await expect(row10.getByText("人工")).toBeVisible();
  const adoptedNow = before + 2;
  await expect(page.getByRole("button", { name: `匯出已採用的 ${adoptedNow} 篇（zip）` })).toBeEnabled();
  // saved in place: the rows are still there
  await expect(row4).toBeVisible();
  await expect(row10).toBeVisible();

  // saved on the server: still there after a reload
  await page.reload();
  await expect(adopt(row4)).toHaveAttribute("aria-pressed", "true");
  await expect(adopt(row10)).toHaveAttribute("aria-pressed", "true");
  await expect(row10.getByRole("combobox", { name: "子資料夾" })).toHaveValue("Technology");
  await expect(row4.getByRole("combobox", { name: "子資料夾" })).toHaveValue("auto");
  const button = page.getByRole("button", { name: `匯出已採用的 ${adoptedNow} 篇（zip）` });
  await expect(button).toBeEnabled();

  // export: capture the download, save it, read its structure with Python's zipfile
  const [download] = await Promise.all([page.waitForEvent("download"), button.click()]);
  expect(download.suggestedFilename()).toMatch(/^mir-export-\d{8}-\d{6}Z\.zip$/);
  const zipPath = testInfo.outputPath(download.suggestedFilename());
  await download.saveAs(zipPath);
  await expect(page.getByTestId("export-done")).toHaveText(`已下載 ${adoptedNow} 篇`);
  await expect(page.getByTestId("export-error")).toHaveCount(0);

  const zip = listZip(zipPath);
  expect(zip.zip_error).toBeNull();
  // metadata.csv is there, with one row per adopted report
  expect(zip.entries).toContain("metadata.csv");
  expect(zip.metadata_rows).toHaveLength(adoptedNow);
  // nothing at the top but metadata.csv and the libraries
  expect(zip.top_level.filter((n) => !["metadata.csv", "Public source", "Internal Insight"].includes(n))).toEqual([]);
  // every .md is <library>/<subfolder>/<4+ digit id>_<title>.md: one per adopted report and no other file
  expect(zip.entries.filter((n) => n !== "metadata.csv")).toHaveLength(adoptedNow);
  expect(zip.reports).toHaveLength(adoptedNow);
  expect(new Set(zip.reports.map((r) => r.id)).size).toBe(adoptedNow);
  expect(new Set(zip.metadata_rows.map((r) => r["檔案路徑"]))).toEqual(new Set(zip.reports.map((r) => r.path)));

  const one = (id: number) => {
    const found = zip.reports.filter((r) => r.id === id);
    expect(found, `report ${id} appears exactly once`).toHaveLength(1);
    return found[0];
  };
  // 4: automatic classification (Exhibition); 10: the reclassified one is in its new folder
  expect(one(4)).toMatchObject({ library: "Public source", category: "Exhibition", title: TITLE_4 });
  expect(one(10)).toMatchObject({ library: "Public source", category: "Technology", title: TITLE_10 });
  expect(one(4).path).toBe(`Public source/Exhibition/0004_${TITLE_4}.md`);
  expect(one(10).path).toBe(`Public source/Technology/0010_${TITLE_10}.md`);
  // the metadata row of 10 says it was filed by hand, the one of 4 automatically
  const meta = (id: string) => zip.metadata_rows.find((r) => r["編號"] === id);
  expect(meta("10")?.["子資料夾"]).toBe("Technology");
  expect(meta("10")?.["分類方式"]).toBe("人工");
  expect(meta("4")?.["子資料夾"]).toBe("Exhibition");
  expect(meta("4")?.["分類方式"]).toBe("自動");

  expect(errors).toEqual([]);
});

test("a row that leaves the 決定 filter after a save stays faded until the page is reloaded", async ({ page }) => {
  const errors = collectPageErrors(page);
  await page.goto("/curate?decision=undecided");
  await login(page);
  const row = page.getByTestId("curate-row").filter({ hasText: TITLE_4 });
  await expect(row).toBeVisible();
  await adopt(row).click();
  await expect(row.getByTestId("off-filter-note")).toHaveText("已採用");
  await expect(row).toHaveClass(/opacity-85/);
  await expect(row).toBeVisible();
  await page.reload();
  await expect(page.getByTestId("curate-total")).toBeVisible();
  await expect(page.getByTestId("curate-row").filter({ hasText: TITLE_4 })).toHaveCount(0);
  expect(errors).toEqual([]);
});
