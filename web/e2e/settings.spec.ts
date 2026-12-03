/**
 * 設定 page (/settings) against the real backend and the test database (tests/e2e_seed.py). The backend has a
 * keywords.json with three made-up topics (E2E-01, E2E-02 are P1 = on by default, E2E-03 is P2 = off), no Tavily key,
 * no AI key and no scheduler (playwright.config.ts: MIR_SCHEDULER=false), so 立即執行一次 must stay disabled and can
 * never start a collection. Whatever a test saves is put back through the API after the test (also a failed one),
 * so the other browser starts from the same settings.
 */
import { expect, test, type Page } from "@playwright/test";
import { collectPageErrors, login } from "./helpers";

const CONFLICT = "設定已在別處被修改，請重新整理";
const NO_SCHEDULER_REASON = "這台伺服器沒有開啟排程功能，不能立即執行";
const NO_SCHEDULER_API = "伺服器沒有開啟排程（MIR_SCHEDULER）";

interface State {
  schedule: { enabled: boolean; weekday: number; hour: number; minute: number; timezone: string };
  limits: { monthly_ai_budget_usd: number; max_searches_per_run: number; max_cost_usd_per_run: number };
  topics: { id: string; name_zh: string; priority: string; enabled: boolean }[];
  budget: { exceeded: boolean };
  scheduler_active: boolean;
  has_search_key: boolean;
  has_ai_key: boolean;
  running: boolean;
  runs: unknown[];
  updated_at: string | null;
}

/** The settings as they were when the test started; null until a test has logged in. */
let original: State | null = null;

const writeHeaders = (baseURL: string | undefined) => ({
  "X-MIR-Request": "1",
  Origin: new URL(baseURL ?? "http://127.0.0.1:5174").origin,
});

async function state(page: Page): Promise<State> {
  const res = await page.request.get("/api/settings");
  expect(res.ok()).toBe(true);
  return (await res.json()) as State;
}

test.afterEach(async ({ page, baseURL }) => {
  if (original === null) return; // the test failed before login: nothing was changed
  const before = original;
  original = null;
  const now = await state(page);
  const body = {
    schedule: {
      enabled: before.schedule.enabled,
      weekday: before.schedule.weekday,
      hour: before.schedule.hour,
      minute: before.schedule.minute,
    },
    limits: before.limits,
    topics: Object.fromEntries(before.topics.map((t) => [t.id, t.enabled])),
    updated_at: now.updated_at,
  };
  const res = await page.request.put("/api/settings", { headers: writeHeaders(baseURL), data: body });
  if (!res.ok()) throw new Error(`clean-up failed: HTTP ${res.status()}`);
});

/** Log in at /settings and remember the settings for the clean-up. */
async function openSettings(page: Page): Promise<State> {
  await page.goto("/settings");
  await login(page);
  await expect(page).toHaveURL(/\/settings$/);
  await expect(page.getByRole("heading", { name: "設定", level: 1 })).toBeVisible();
  original = await state(page);
  return original;
}

const hourInput = (page: Page) => page.getByLabel("時", { exact: true });
const minuteInput = (page: Page) => page.getByLabel("分", { exact: true });
const saveButton = (page: Page) => page.getByRole("button", { name: "儲存設定" });
const topicBox = (page: Page, id: string) => page.getByRole("checkbox", { name: new RegExp(id) });

test("shows the schedule, the limits and the three topics from keywords.json", async ({ page }) => {
  const errors = collectPageErrors(page);
  const start = await openSettings(page);
  expect(start.topics.map((t) => t.id)).toEqual(["E2E-01", "E2E-02", "E2E-03"]);

  await expect(page.getByLabel("星期")).toHaveValue(String(start.schedule.weekday));
  await expect(hourInput(page)).toHaveValue(String(start.schedule.hour));
  await expect(minuteInput(page)).toHaveValue(String(start.schedule.minute));
  await expect(page.getByLabel("啟用每週排程")).not.toBeChecked();
  await expect(page.getByTestId("next-run")).toContainText("排程關閉中");
  await expect(page.getByLabel("每月 AI 花費上限（US$）")).toHaveValue("10");

  await expect(page.getByTestId("topic-count")).toHaveText("已啟用 2／3");
  await expect(page.getByTestId("group-P1")).toContainText("P1（2／2）");
  await expect(page.getByTestId("group-P2")).toContainText("P2（0／1）");
  await expect(topicBox(page, "E2E-01")).toBeChecked();
  await expect(topicBox(page, "E2E-02")).toBeChecked();
  await expect(topicBox(page, "E2E-03")).not.toBeChecked();
  await expect(page.getByText("E2E-01 測試主題一")).toBeVisible();

  await expect(page.getByTestId("scheduler-off")).toContainText("這台伺服器沒有開啟排程功能");
  await expect(page.getByRole("alert")).toHaveCount(0); // no budget banner, no topic error, no validation error
  await expect(saveButton(page)).toBeDisabled(); // nothing changed yet
  await expect(page.getByText("還沒有執行過")).toBeVisible();
  expect(errors).toEqual([]);
});

test("a changed hour and topic are saved and still there after a reload", async ({ page }) => {
  const errors = collectPageErrors(page);
  await openSettings(page);

  await hourInput(page).fill("5");
  await topicBox(page, "E2E-03").check();
  await expect(page.getByText("有還沒儲存的修改", { exact: true })).toBeVisible();
  await expect(page.getByTestId("topic-count")).toHaveText("已啟用 3／3");
  await expect(saveButton(page)).toBeEnabled();
  await saveButton(page).click();
  await expect(page.getByText("已儲存", { exact: true })).toBeVisible();
  await expect(saveButton(page)).toBeDisabled();

  await page.reload();
  await expect(page.getByRole("heading", { name: "設定", level: 1 })).toBeVisible();
  await expect(hourInput(page)).toHaveValue("5");
  await expect(minuteInput(page)).toHaveValue("0");
  await expect(topicBox(page, "E2E-03")).toBeChecked();
  await expect(page.getByTestId("topic-count")).toHaveText("已啟用 3／3");
  await expect(page.getByTestId("group-P2")).toContainText("P2（1／1）");

  const saved = await state(page);
  expect(saved.schedule.hour).toBe(5);
  expect(saved.topics.find((t) => t.id === "E2E-03")?.enabled).toBe(true);
  expect(saved.updated_at).not.toBeNull();
  expect(errors).toEqual([]);
});

test("a save from a stale page is refused with the conflict message and changes nothing", async ({ page, context }) => {
  const errors = collectPageErrors(page);
  await openSettings(page);
  const second = await context.newPage();
  await second.goto("/settings");
  await expect(second.getByRole("heading", { name: "設定", level: 1 })).toBeVisible();

  await hourInput(page).fill("4");
  await saveButton(page).click();
  await expect(page.getByText("已儲存", { exact: true })).toBeVisible();

  await minuteInput(second).fill("30");
  await saveButton(second).click();
  await expect(second.getByRole("alert").filter({ hasText: CONFLICT })).toBeVisible();

  const saved = await state(page);
  expect(saved.schedule.hour).toBe(4); // the first save won
  expect(saved.schedule.minute).toBe(0); // the stale one wrote nothing
  expect(errors).toEqual([]);
});

test("立即執行一次 is disabled because this server has no scheduler, and the server refuses it too", async ({
  page,
  baseURL,
}) => {
  const errors = collectPageErrors(page);
  await openSettings(page);

  await expect(page.getByRole("button", { name: "立即執行一次" })).toBeDisabled();
  await expect(page.getByTestId("run-now-blocked")).toHaveText(NO_SCHEDULER_REASON);

  // the e2e server has no keys at all: only the first reason is shown, the API says what is missing
  const s = await state(page);
  expect(s.scheduler_active).toBe(false);
  expect(s.has_search_key).toBe(false);
  expect(s.has_ai_key).toBe(false);
  expect(s.running).toBe(false);

  const res = await page.request.put("/api/settings/run-now", { headers: writeHeaders(baseURL), data: {} });
  expect(res.status()).toBe(501);
  expect(((await res.json()) as { detail: string }).detail).toBe(NO_SCHEDULER_API);
  expect((await state(page)).runs).toEqual([]); // nothing was started
  expect(errors).toEqual([]);
});

test("the live-activity page has no budget banner, and the menu opens 設定", async ({ page }) => {
  const errors = collectPageErrors(page);
  await openSettings(page);
  await expect(page.getByRole("link", { name: "設定" })).toBeVisible();

  const answered = page.waitForResponse((r) => new URL(r.url()).pathname === "/api/settings" && r.status() === 200);
  await page.goto("/activity");
  await expect(page.getByRole("heading", { name: "即時動態", level: 1 })).toBeVisible();
  await answered;
  await expect(page.getByTestId("budget-banner")).toHaveCount(0);
  await expect(page.getByText(/已達上限/)).toHaveCount(0);
  expect(errors).toEqual([]);
});
