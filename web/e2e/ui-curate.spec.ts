/**
 * UI dark redesign: the count row and the cards of the 挑選與歸類 page (/curate), in a real browser against the real
 * backend and the test database. Scenario ids UC-xx are from docs/features/ui_curate.feature.
 *
 * The seeded numbers (tests/e2e_seed.py) this spec relies on:
 * - 高/中 reports that the default list shows: 1, 2, 3, 4, 7, 10, 11 (7 in all); 1 and 7 are adopted, so
 *   待挑選 = 5 (2, 3, 4, 10, 11).
 * - 本週新增 = 2: reports 10 and 11 are "found" this week (seeded at the Monday of the current Taiwan week).
 * - 相關度 低: reports 5, 13, 14, the long-title report 15 and 20 paging reports (16-35) = 24 (two pages).
 * Reports 4 and 10 are put back to 未決定 and the automatic classification after every test, as curate.spec.ts does.
 */
import { expect, test, type Locator, type Page } from "@playwright/test";
import { collectPageErrors, login } from "./helpers";

const REPORTS = [4, 10];
const TITLE_4 = "E2E 04 展會回顧";
const LONG_TITLE_START = "SupercalifragilisticIndustrial";
const UNDECIDED = 5;
const THIS_WEEK = 2;
const LOW_TOTAL = 24;
const ADOPTED = 2; // tests/e2e_seed.py ADOPTED_IDS (reports 1 and 7)

// rgb of the theme colours (CLAUDE.md: text #EEEDE9, canvas #1C1C1B)
const FG = "rgb(238, 237, 233)";
const CANVAS = "rgb(28, 28, 27)";

test.afterEach(async ({ page, baseURL }) => {
  const headers = { "X-MIR-Request": "1", Origin: new URL(baseURL ?? "http://127.0.0.1:5174").origin };
  for (const id of REPORTS) {
    for (const [path, data] of [
      ["decision", { decision: "undecided" }],
      ["classification", { library: null, category: null }],
    ] as const) {
      const res = await page.request.put(`/api/reports/${id}/${path}`, { headers, data });
      if (!res.ok() && res.status() !== 401) throw new Error(`clean-up ${id} ${path} failed: HTTP ${res.status()}`);
    }
  }
});

/** Open a page of the app: the login page comes first and sends us back to where we wanted to go. */
async function open(page: Page, url = "/curate"): Promise<void> {
  await page.goto(url);
  await login(page);
  await expect(page.getByRole("heading", { name: "挑選與歸類" })).toBeVisible();
}

/** The Monday of the current week in Taiwan time (Asia/Taipei), as YYYY-MM-DD. Not the machine's local time. */
function taipeiMonday(now = new Date()): string {
  const parts = Object.fromEntries(
    new Intl.DateTimeFormat("en-US", {
      timeZone: "Asia/Taipei",
      year: "numeric",
      month: "2-digit",
      day: "2-digit",
      weekday: "short",
    })
      .formatToParts(now)
      .map((p) => [p.type, p.value]),
  );
  const sinceMonday = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"].indexOf(parts.weekday);
  const day = new Date(Date.UTC(Number(parts.year), Number(parts.month) - 1, Number(parts.day)));
  day.setUTCDate(day.getUTCDate() - sinceMonday);
  return day.toISOString().slice(0, 10);
}

const undecidedCount = (page: Page) => page.getByTestId("count-undecided");
const thisWeekCount = (page: Page) => page.getByTestId("count-this-week");
const filterBar = (page: Page) => page.getByRole("group", { name: "篩選" });
const cards = (page: Page) => page.getByTestId("curate-row");
const button = (card: Locator, name: string) => card.getByRole("button", { name, exact: true });

// ---------------------------------------------------------------------------------------------- count row

test("UC-01 the count row under the title shows 待挑選 5 and 本週新增 2; the numbers are bold, nothing is coloured", async ({
  page,
}) => {
  const errors = collectPageErrors(page);
  await open(page);
  await expect(undecidedCount(page)).toHaveText(new RegExp(`^\\s*待挑選\\s*${UNDECIDED}\\s*$`));
  await expect(thisWeekCount(page)).toHaveText(new RegExp(`^\\s*本週新增\\s*${THIS_WEEK}\\s*$`));
  // under the title, above the list line and the list
  const heading = (await page.getByRole("heading", { name: "挑選與歸類" }).boundingBox())!;
  const first = (await undecidedCount(page).boundingBox())!;
  expect(first.y).toBeGreaterThanOrEqual(heading.y + heading.height - 1);
  await expect(page.getByTestId("curate-total")).toHaveText("共 7 篇，第 1 / 1 頁");

  for (const [count, number] of [
    [undecidedCount(page), String(UNDECIDED)],
    [thisWeekCount(page), String(THIS_WEEK)],
  ] as const) {
    const num = count.getByText(number, { exact: true });
    await expect(num).toHaveCSS("font-weight", "600");
    await expect(num).toHaveCSS("color", FG);
    // the same size as the words, and the words are not bold
    const size = await count.evaluate((el) => getComputedStyle(el).fontSize);
    await expect(num).toHaveCSS("font-size", size);
    expect(Number(await count.evaluate((el) => getComputedStyle(el).fontWeight))).toBeLessThan(600);
    await expect(count).toHaveCSS("border-top-width", "0px");
  }
  expect(errors).toEqual([]);
});

test("UC-02 the numbers do not follow the filter of the list", async ({ page }) => {
  await open(page, "/curate?topic=MT-08");
  // MT-08 has only reports 1 and 7 among the high and medium ones, both adopted
  await expect(page.getByTestId("curate-total")).toHaveText("共 2 篇，第 1 / 1 頁");
  await expect(undecidedCount(page)).toHaveText(new RegExp(`待挑選\\s*${UNDECIDED}`));
  await expect(thisWeekCount(page)).toHaveText(new RegExp(`本週新增\\s*${THIS_WEEK}`));
});

test("UC-03 clicking 待挑選 shows only the undecided reports and drops the other filters", async ({ page }) => {
  const errors = collectPageErrors(page);
  await open(page, "/curate?topic=MT-08");
  await expect(undecidedCount(page)).toHaveText(new RegExp(`待挑選\\s*${UNDECIDED}`));
  await undecidedCount(page).click();

  await expect(page).toHaveURL(/decision=undecided/);
  expect(new URL(page.url()).searchParams.has("topic")).toBe(false);
  await expect(filterBar(page).getByLabel("決定")).toHaveValue("undecided");
  await expect(filterBar(page).getByLabel("主題")).toHaveValue("");
  await expect(page.getByTestId("curate-total")).toHaveText(`共 ${UNDECIDED} 篇，第 1 / 1 頁`);
  await expect(cards(page)).toHaveCount(UNDECIDED);
  for (const card of await cards(page).all()) {
    await expect(button(card, "未決定")).toHaveAttribute("aria-pressed", "true");
  }
  // the numbers did not change with the list
  await expect(undecidedCount(page)).toHaveText(new RegExp(`待挑選\\s*${UNDECIDED}`));
  expect(errors).toEqual([]);
});

test("UC-04 clicking 本週新增 shows the reports found since this Monday (Taipei) and drops the other filters", async ({
  page,
}) => {
  const errors = collectPageErrors(page);
  const monday = taipeiMonday();
  await open(page, "/curate?topic=MT-08");
  await thisWeekCount(page).click();

  await expect(page).toHaveURL(/date_field=found/);
  const params = new URL(page.url()).searchParams;
  expect(params.get("from")).toBe(monday);
  expect(params.has("topic")).toBe(false);
  expect(params.has("decision")).toBe(false);
  await expect(filterBar(page).getByLabel("日期依據")).toHaveValue("found");
  await expect(filterBar(page).getByLabel("從")).toHaveValue(monday);
  await expect(page.getByTestId("curate-total")).toHaveText(`共 ${THIS_WEEK} 篇，第 1 / 1 頁`);
  await expect(cards(page)).toHaveCount(THIS_WEEK);
  await expect(cards(page).filter({ hasText: "E2E 10" })).toHaveCount(1);
  await expect(cards(page).filter({ hasText: "E2E 11" })).toHaveCount(1);
  expect(errors).toEqual([]);
});

test("UC-06 when the numbers cannot be read the row shows 「—」, logs an error, and the list works", async ({ page }) => {
  const logged: string[] = [];
  page.on("console", (msg) => {
    if (msg.type() === "error") logged.push(msg.text());
  });
  // only the two count requests (page_size=1) fail
  await page.route(
    (url) => url.pathname === "/api/curation/reports" && url.searchParams.get("page_size") === "1",
    (route) => route.abort(),
  );
  await open(page);
  await expect(undecidedCount(page)).toContainText("—");
  await expect(thisWeekCount(page)).toContainText("—");
  await expect(undecidedCount(page)).not.toHaveText(/\b0\b/);
  await expect(thisWeekCount(page)).not.toHaveText(/\b0\b/);
  await expect(page.getByTestId("curate-total")).toHaveText("共 7 篇，第 1 / 1 頁");
  await expect(cards(page)).toHaveCount(7);
  expect(logged.some((text) => text.includes("curate-counts"))).toBe(true);
});

test("UC-14 已採用 N: clicking it shows only the adopted reports, every relevance level, and drops the other filters", async ({
  page,
}) => {
  const errors = collectPageErrors(page);
  await open(page, "/curate?topic=MT-08");
  const adoptedCount = page.getByTestId("count-adopted");
  await expect(adoptedCount).toHaveText(new RegExp(`已採用\\s*${ADOPTED}`));
  await adoptedCount.click();

  await expect(page).toHaveURL(/decision=adopted/);
  const params = new URL(page.url()).searchParams;
  expect(params.get("relevance")).toBe("any");
  expect(params.has("topic")).toBe(false);
  await expect(filterBar(page).getByLabel("決定")).toHaveValue("adopted");
  await expect(filterBar(page).getByLabel("主題")).toHaveValue("");
  await expect(page.getByTestId("curate-total")).toHaveText(`共 ${ADOPTED} 篇，第 1 / 1 頁`);
  await expect(cards(page)).toHaveCount(ADOPTED);
  for (const card of await cards(page).all()) {
    await expect(button(card, "採用")).toHaveAttribute("aria-pressed", "true");
  }
  expect(errors).toEqual([]);
});

test("UC-07 after a save the number follows: adopting an undecided report makes 待挑選 5 into 4", async ({ page }) => {
  const errors = collectPageErrors(page);
  await open(page);
  await expect(undecidedCount(page)).toHaveText(new RegExp(`待挑選\\s*${UNDECIDED}`));
  const card = cards(page).filter({ hasText: TITLE_4 });
  await button(card, "採用").click();
  await expect(button(card, "採用")).toHaveAttribute("aria-pressed", "true");
  await expect(undecidedCount(page)).toHaveText(new RegExp(`待挑選\\s*${UNDECIDED - 1}`));
  // and back
  await button(card, "未決定").click();
  await expect(button(card, "未決定")).toHaveAttribute("aria-pressed", "true");
  await expect(undecidedCount(page)).toHaveText(new RegExp(`待挑選\\s*${UNDECIDED}`));
  expect(errors).toEqual([]);
});

// ---------------------------------------------------------------------------------------------- cards

test("UC-08 the list is cards, not a table, and each card has the title, tags, readers and the controls", async ({
  page,
}) => {
  await open(page);
  await expect(page.locator("table")).toHaveCount(0);
  await expect(page.locator("article[data-testid=curate-row]")).toHaveCount(7);
  const card = cards(page).filter({ hasText: TITLE_4 });
  await expect(card.getByRole("link", { name: TITLE_4 })).toHaveAttribute("href", "/reports/4");
  await expect(card).toContainText("expo.example.com · EV-01");
  await expect(card).toContainText("2026-07-05");
  await expect(card).toContainText("展會重點整理。");
  await expect(card.getByTestId("reader-scores")).toHaveText("業務 1 · 研發 1 · PM 3 · 主管 2");
  for (const name of ["採用", "不採用", "未決定"]) await expect(button(card, name)).toBeVisible();
  await expect(card.getByRole("combobox", { name: "文件庫" })).toBeVisible();
  await expect(card.getByRole("combobox", { name: "子資料夾" })).toBeVisible();
  // the warnings of E2E 03 (needs review) and the tags are on its card
  await expect(cards(page).filter({ hasText: "E2E 03" })).toContainText("需人工確認");
});

test("UC-09 on a card: adopt (the button turns light), change the 子資料夾, reload: it is still saved", async ({ page }) => {
  const errors = collectPageErrors(page);
  await open(page);
  const card = cards(page).filter({ hasText: TITLE_4 });
  await button(card, "採用").click();
  await expect(button(card, "採用")).toHaveAttribute("aria-pressed", "true");
  await expect(button(card, "採用")).toHaveCSS("background-color", FG);
  await expect(button(card, "採用")).toHaveCSS("color", CANVAS);
  await expect(button(card, "未決定")).not.toHaveCSS("background-color", FG);

  await card.getByRole("combobox", { name: "子資料夾" }).selectOption("Technology");
  await expect(card.getByText("人工")).toBeVisible();
  await expect(card).toBeVisible(); // saved in place

  await page.reload();
  await expect(button(card, "採用")).toHaveAttribute("aria-pressed", "true");
  await expect(card.getByRole("combobox", { name: "子資料夾" })).toHaveValue("Technology");
  expect(errors).toEqual([]);
});

test("UC-10 a saved card that no longer fits the filter stays, faded to 85%, with the note until the page is reloaded", async ({
  page,
}) => {
  const errors = collectPageErrors(page);
  await open(page, "/curate?decision=undecided");
  const card = cards(page).filter({ hasText: TITLE_4 });
  await button(card, "不採用").click();
  await expect(card.getByTestId("off-filter-note")).toHaveText("不採用");
  await expect(card).toHaveCSS("opacity", "0.85");
  await expect(card).toBeVisible();
  await page.reload();
  await expect(page.getByTestId("curate-total")).toBeVisible();
  await expect(cards(page).filter({ hasText: TITLE_4 })).toHaveCount(0);
  expect(errors).toEqual([]);
});

/**
 * The real colours the browser paints, not the class names: every text on a faded card must still be readable
 * (4.5:1). The card's own opacity blends text and background with the page behind it. Run in the page because only
 * the browser knows the final colours (theme colours, transparent chip backgrounds, native selects).
 */
async function contrastOfFadedCard(card: Locator, filter: { only?: string[]; skip?: string[] }) {
  return card.evaluate((root, f) => {
    const canvas = document.createElement("canvas");
    canvas.width = canvas.height = 1;
    const ctx = canvas.getContext("2d", { willReadFrequently: true })!;
    type Rgb = [number, number, number];
    const paint = (base: Rgb, css: string): Rgb => {
      ctx.clearRect(0, 0, 1, 1);
      ctx.fillStyle = `rgb(${base.join(",")})`;
      ctx.fillRect(0, 0, 1, 1);
      ctx.fillStyle = "#010203";
      ctx.fillStyle = css;
      if (ctx.fillStyle === "#010203") throw new Error(`cannot read the colour ${css}`);
      ctx.fillRect(0, 0, 1, 1);
      const d = ctx.getImageData(0, 0, 1, 1).data;
      return [d[0], d[1], d[2]];
    };
    const mix = (a: Rgb, b: Rgb, t: number): Rgb => [0, 1, 2].map((i) => t * a[i] + (1 - t) * b[i]) as Rgb;
    const lin = (v: number) => ((v /= 255) <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4);
    const lum = (c: Rgb) => 0.2126 * lin(c[0]) + 0.7152 * lin(c[1]) + 0.0722 * lin(c[2]);
    const ratio = (a: Rgb, b: Rgb) => (Math.max(lum(a), lum(b)) + 0.05) / (Math.min(lum(a), lum(b)) + 0.05);

    // what is behind the card: the page
    const backdrop = paint(paint([0, 0, 0], getComputedStyle(document.documentElement).backgroundColor), getComputedStyle(document.body).backgroundColor);
    const opacity = Number.parseFloat(getComputedStyle(root).opacity);
    const out: { text: string; ratio: number }[] = [];
    for (const el of Array.from(root.querySelectorAll("*"))) {
      if (el.tagName === "OPTION" || el.closest(".sr-only")) continue;
      const own = Array.from(el.childNodes)
        .filter((n) => n.nodeType === 3)
        .map((n) => (n.textContent ?? "").trim())
        .join(" ")
        .trim();
      const text = el instanceof HTMLSelectElement ? (el.options[el.selectedIndex]?.text ?? "") : own;
      if (!text || (f.only && !f.only.includes(text)) || f.skip?.includes(text)) continue;
      const chain: Element[] = [];
      for (let n: Element | null = el; n && n !== root; n = n.parentElement) chain.unshift(n);
      // opacity inside the card (a disabled button, for example) is not what is tested here
      if (chain.some((n) => Number.parseFloat(getComputedStyle(n).opacity) < 1)) continue;
      let bg = backdrop;
      for (const n of [root, ...chain]) bg = paint(bg, getComputedStyle(n).backgroundColor);
      const fg = paint(bg, getComputedStyle(el).color);
      out.push({ text, ratio: Math.round(ratio(mix(fg, backdrop, opacity), mix(bg, backdrop, opacity)) * 100) / 100 });
    }
    return { opacity, out };
  }, filter);
}

test("UC-10 faded card: every text (title, source, summary, readers, note, buttons) still has a 4.5:1 contrast", async ({
  page,
}) => {
  await open(page, "/curate?decision=undecided");
  const card = cards(page).filter({ hasText: TITLE_4 });
  await button(card, "不採用").click();
  await expect(card.getByTestId("off-filter-note")).toBeVisible();
  await expect(card).toHaveCSS("opacity", "0.85");
  await page.waitForTimeout(600); // let the 0.2 s transitions finish: the colours below are the final ones
  const { opacity, out } = await contrastOfFadedCard(card, { skip: ["高", "中"] });
  expect(opacity).toBeLessThan(1);
  expect(out.length).toBeGreaterThan(8); // title, source line, date, summary, readers, buttons, selects, note ...
  expect(out.filter((x) => x.ratio < 4.5)).toEqual([]);
});

test("UC-10 faded card: the relevance tag (sage green 高 / warm sand 中) still has a 4.5:1 contrast", async ({ page }) => {
  await open(page, "/curate?decision=undecided");
  const card = cards(page).filter({ hasText: TITLE_4 }); // relevance 中
  await button(card, "不採用").click();
  await expect(card.getByTestId("off-filter-note")).toBeVisible();
  await expect(card).toHaveCSS("opacity", "0.85");
  await page.waitForTimeout(600);
  const { out } = await contrastOfFadedCard(card, { only: ["高", "中"] });
  expect(out).toHaveLength(1);
  expect(out.filter((x) => x.ratio < 4.5)).toEqual([]);
});

test("UC-11 more than one page: 下一頁 shows the second page of cards", async ({ page }) => {
  const errors = collectPageErrors(page);
  await open(page, "/curate?relevance=低");
  await expect(page.getByTestId("curate-total")).toHaveText(`共 ${LOW_TOTAL} 篇，第 1 / 2 頁`);
  await expect(cards(page)).toHaveCount(20);
  const firstTitles = await cards(page).getByRole("link").allTextContents();

  await page.getByRole("button", { name: "下一頁" }).click();
  await expect(page.getByTestId("curate-total")).toHaveText(`共 ${LOW_TOTAL} 篇，第 2 / 2 頁`);
  await expect(page).toHaveURL(/page=2/);
  await expect(cards(page)).toHaveCount(LOW_TOTAL - 20);
  const secondTitles = await cards(page).getByRole("link").allTextContents();
  expect(secondTitles.filter((t) => firstTitles.includes(t))).toEqual([]);
  await expect(page.getByRole("button", { name: "下一頁" })).toBeDisabled();

  await page.getByRole("button", { name: "上一頁" }).click();
  await expect(page.getByTestId("curate-total")).toHaveText(`共 ${LOW_TOTAL} 篇，第 1 / 2 頁`);
  await expect(cards(page)).toHaveCount(20);
  expect(errors).toEqual([]);
});

test("UC-12 at 375px wide a long title with no spaces does not widen the page; readers and buttons are on separate lines", async ({
  page,
}) => {
  const errors = collectPageErrors(page);
  await page.setViewportSize({ width: 375, height: 800 });
  await open(page, "/curate?relevance=低&source=long-title.example.com");
  const card = cards(page).filter({ hasText: LONG_TITLE_START });
  await expect(card).toHaveCount(1);
  await expect(card).toBeVisible();

  // no horizontal scroll bar
  const widths = await page.evaluate(() => ({
    client: document.documentElement.clientWidth,
    root: document.documentElement.scrollWidth,
    body: document.body.scrollWidth,
  }));
  expect(widths.root).toBeLessThanOrEqual(widths.client);
  expect(widths.body).toBeLessThanOrEqual(widths.client);

  const inside = async (locator: Locator, what: string) => {
    const box = await locator.boundingBox();
    expect(box, `${what} has a box`).not.toBeNull();
    expect(box!.x, `${what} starts inside the screen`).toBeGreaterThanOrEqual(0);
    expect(box!.x + box!.width, `${what} ends inside the screen`).toBeLessThanOrEqual(375 + 0.5);
    return box!;
  };
  const cardBox = await inside(card, "the card");
  const title = await inside(card.getByRole("link"), "the title");
  expect(title.x + title.width).toBeLessThanOrEqual(cardBox.x + cardBox.width + 0.5);

  // readers and the decision buttons: separate lines, all visible and clickable
  const readers = await inside(card.getByTestId("reader-scores"), "the reader scores");
  for (const name of ["採用", "不採用", "未決定"]) {
    const box = await inside(button(card, name), `the button ${name}`);
    const apart = box.y >= readers.y + readers.height - 1 || readers.y >= box.y + box.height - 1;
    expect(apart, `the button ${name} is on another line than the reader scores`).toBe(true);
  }
  await inside(card.getByRole("combobox", { name: "文件庫" }), "the 文件庫 select");
  await inside(card.getByRole("combobox", { name: "子資料夾" }), "the 子資料夾 select");
  await button(card, "採用").click({ trial: true });
  expect(errors).toEqual([]);
});
