/**
 * 挑選與歸類 panel on the report detail page, against the real backend and the test database.
 * Report 14 is put back to 未決定 and automatic classification after every run (also a failed one),
 * so the other specs and the other browser see the same data.
 */
import { expect, test } from "@playwright/test";
import { collectPageErrors, login } from "./helpers";

const REPORT = 14;

test.afterEach(async ({ page, baseURL }) => {
  // through the API (the page may be anywhere, even on the login page). Same headers as the page sends.
  const headers = { "X-MIR-Request": "1", Origin: new URL(baseURL ?? "http://127.0.0.1:5174").origin };
  const reset = async (path: string, data: object) => {
    const res = await page.request.put(`/api/reports/${REPORT}/${path}`, { headers, data });
    // 401: the test failed before login, so nothing was changed
    if (!res.ok() && res.status() !== 401) throw new Error(`clean-up ${path} failed: HTTP ${res.status()}`);
  };
  await reset("decision", { decision: "undecided" });
  await reset("classification", { library: null, category: null });
});

test("detail page: adopt, change the subfolder, go back to automatic; history follows; survives reload", async ({ page }) => {
  const errors = collectPageErrors(page);
  await page.goto(`/reports/${REPORT}`);
  await login(page);
  const panel = page.getByTestId("curation-panel");
  const adopt = panel.getByRole("button", { name: "採用", exact: true });
  const undecided = panel.getByRole("button", { name: "未決定" });
  await expect(adopt).toBeVisible();
  await expect(undecided).toHaveAttribute("aria-pressed", "true");
  const before = await panel.getByTestId("history-row").count();

  await adopt.click();
  await expect(adopt).toHaveAttribute("aria-pressed", "true");
  const category = panel.getByRole("combobox", { name: "子資料夾" });
  await category.selectOption("Technology");
  await expect(panel.getByText("人工")).toBeVisible();
  await expect(category).toHaveValue("Technology");
  await expect(panel.getByTestId("history-row")).toHaveCount(before + 2);

  // saved on the server: still there after a reload
  await page.reload();
  await expect(panel.getByRole("button", { name: "採用", exact: true })).toHaveAttribute("aria-pressed", "true");
  await expect(panel.getByRole("combobox", { name: "子資料夾" })).toHaveValue("Technology");

  // back to automatic and undecided
  await panel.getByRole("combobox", { name: "子資料夾" }).selectOption({ index: 0 });
  await expect(panel.getByText("人工")).toHaveCount(0);
  await panel.getByRole("button", { name: "未決定" }).click();
  await expect(panel.getByRole("button", { name: "未決定" })).toHaveAttribute("aria-pressed", "true");
  await expect(panel.getByTestId("history-row")).toHaveCount(before + 4);
  await panel.locator("summary").click();
  await expect(panel.getByTestId("history-row").first()).toContainText("採用 → 未決定");

  expect(errors).toEqual([]);
});
