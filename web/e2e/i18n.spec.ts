/**
 * Interface language (docs/features/i18n.feature L-01 to L-15), in a real browser against the real backend and
 * the test database (tests/e2e_seed.py).
 *
 * Each test starts with an empty browser (no localStorage), so the first screen is what a new visitor sees: English
 * (D1). `test.use({ storageState })` is set in this file on purpose: if the project later gets a global default of
 * zh-Hant for the older specs (they match Chinese text; see the note to the manager), this file still starts empty.
 * The seeded data (report titles, topic names, summaries) is Chinese on purpose: it is data and must stay as it is,
 * so the checks for "no Chinese in the English interface" look at the interface elements only (menu, header,
 * headings, buttons, table headers, alerts), never at the cards' own text.
 */
import { expect, test, type Page } from "@playwright/test";
import { collectPageErrors, seed } from "./helpers";

test.use({ storageState: { cookies: [], origins: [] } });
// Same reason as framed.spec.ts: Chromium refuses to load 127.0.0.1 inside a "public" page, which the L-15 test needs.
test.use({ launchOptions: { args: ["--disable-features=LocalNetworkAccessChecks"] } });

const CJK = /[⺀-〿぀-ヿ㐀-鿿豈-﫿＀-￯]/;

async function signInEnglish(page: Page, password = seed.password): Promise<void> {
  await page.getByLabel("Username").fill(seed.username);
  await page.getByLabel("Password").fill(password);
  await page.getByRole("button", { name: "Sign in" }).click();
}

async function signInChinese(page: Page): Promise<void> {
  await page.getByLabel("帳號").fill(seed.username);
  await page.getByLabel("密碼").fill(seed.password);
  await page.getByRole("button", { name: "登入" }).click();
}

/** The text of the interface parts of the page (not the data cards). `extra` adds selectors that hold no data. */
async function interfaceTexts(page: Page, extra: string[] = []): Promise<string[]> {
  const selector = ["nav", "header", "h2", "legend", "th", "button", "[role=alert]", "[role=status]", ...extra].join(",");
  return page.locator(selector).evaluateAll((els) =>
    els.flatMap((el) => {
      const own = (el as HTMLElement).innerText ?? "";
      const attrs = ["aria-label", "title", "placeholder"].map((a) => el.getAttribute(a) ?? "");
      const inner = Array.from(el.querySelectorAll("[aria-label],[title]")).flatMap((c) => [c.getAttribute("aria-label") ?? "", c.getAttribute("title") ?? ""]);
      return [own, ...attrs, ...inner];
    }),
  );
}

async function expectEnglishInterface(page: Page, what: string, extra: string[] = []): Promise<void> {
  // the language option named 中文 keeps that name in both languages (i18n_plan.md 3.4)
  const texts = (await interfaceTexts(page, extra)).filter((t) => CJK.test(t) && t.trim() !== "中文");
  expect(texts, `${what}: Chinese in the English interface`).toEqual([]);
}

/** Sign in on the English login page (that is what a new visitor gets), then open `path` and wait for `ready`. */
async function openEnglish(page: Page, path: string, ready: () => Promise<void>): Promise<void> {
  await page.goto("/login");
  await signInEnglish(page);
  await expect(page.getByRole("button", { name: "Sign out" })).toBeVisible(); // the header shows at any width; the menu does not on a phone
  if (path !== "/activity") await page.goto(path); // sign-in lands on /activity
  await ready();
}

const PAGES: { path: string; name: string; ready: (p: Page) => Promise<void>; extra?: string[] }[] = [
  { path: "/activity", name: "live activity", ready: (p) => expect(p.getByRole("heading", { level: 1 })).toContainText("Live Activity") },
  { path: "/upload", name: "upload", ready: (p) => expect(p.getByRole("heading", { level: 1 })).toContainText("Upload"), extra: ["label"] },
  { path: "/curate", name: "review and classify", ready: (p) => expect(p.getByRole("heading", { level: 1 })).toContainText("Review & Classify") },
  { path: "/reports/1", name: "report detail", ready: (p) => expect(p.locator("main h1")).toBeVisible() },
  { path: "/newsletter", name: "newsletter", ready: (p) => expect(p.getByRole("heading", { level: 1 })).toContainText("Newsletter") },
  { path: "/settings", name: "settings", ready: (p) => expect(p.getByRole("heading", { level: 1 })).toContainText("Settings"), extra: ["option"] },
  { path: "/no-such-page", name: "not found", ready: (p) => expect(p.getByRole("heading", { level: 1 })).toBeVisible() },
];

// ---------- L-03: first visit ----------

test("L-03 a browser that never chose a language sees the English login page", async ({ page }) => {
  const errors = collectPageErrors(page);
  await page.goto("/login");
  await expect(page.getByLabel("Username")).toBeVisible();
  await expect(page.getByLabel("Password")).toBeVisible();
  await expect(page.getByRole("button", { name: "Sign in" })).toBeVisible();
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Market Intelligence Dashboard");
  await expectEnglishInterface(page, "login page", ["label", "h1", "p"]);
  expect(await page.evaluate(() => localStorage.getItem("mir.lang"))).toBeNull(); // looking is not choosing
  expect(errors).toEqual([]);
});

test("L-03 a bad stored value is ignored: English again", async ({ page }) => {
  await page.addInitScript(() => localStorage.setItem("mir.lang", "klingon"));
  await page.goto("/login");
  await expect(page.getByRole("button", { name: "Sign in" })).toBeVisible();
});

// ---------- L-01, L-02, L-11: the switch ----------

test("L-01 the settings page switches the whole interface at once, with no save button and no request", async ({ page }) => {
  const errors = collectPageErrors(page);
  await openEnglish(page, "/settings", () => expect(page.getByRole("heading", { name: "Settings", level: 1 })).toBeVisible());
  const group = page.getByRole("radiogroup", { name: "Language" });
  await expect(group).toBeVisible();
  await expect(group.getByRole("radio", { name: "English" })).toBeChecked();
  await expect(page.getByRole("link", { name: "Live Activity" })).toBeVisible();

  const requests: string[] = [];
  page.on("request", (r) => {
    if (new URL(r.url()).pathname.startsWith("/api/")) requests.push(`${r.method()} ${new URL(r.url()).pathname}`);
  });
  await group.getByRole("radio", { name: "中文" }).click();

  await expect(page.getByRole("heading", { name: "設定", level: 1 })).toBeVisible();
  await expect(page.getByRole("link", { name: "即時動態" })).toBeVisible();
  await expect(page.getByRole("link", { name: "挑選與歸類" })).toBeVisible();
  await expect(page.getByRole("button", { name: "登出" })).toBeVisible();
  await expect(page.getByRole("radiogroup", { name: "語言" }).getByRole("radio", { name: "中文" })).toBeChecked();
  await expect(page.getByRole("link", { name: "Live Activity" })).toHaveCount(0);
  expect(requests.filter((r) => !r.startsWith("GET "))).toEqual([]);

  await page.getByRole("radiogroup", { name: "語言" }).getByRole("radio", { name: "English" }).click();
  await expect(page.getByRole("heading", { name: "Settings", level: 1 })).toBeVisible();
  await expect(page.getByRole("link", { name: "Live Activity" })).toBeVisible();
  expect(errors).toEqual([]);
});

test("L-11 the html lang attribute is en in English and zh-Hant in Chinese", async ({ page }) => {
  await page.goto("/login");
  await expect(page.locator("html")).toHaveAttribute("lang", "en");
  await signInEnglish(page);
  await expect(page.getByRole("button", { name: "Sign out" })).toBeVisible(); // the login has finished: going away now would abort it
  await page.goto("/settings");
  await expect(page.getByRole("heading", { name: "Settings", level: 1 })).toBeVisible();
  await expect(page.locator("html")).toHaveAttribute("lang", "en");
  await page.getByRole("radio", { name: "中文" }).click();
  await expect(page.locator("html")).toHaveAttribute("lang", "zh-Hant");
  await page.getByRole("radio", { name: "English" }).click();
  await expect(page.locator("html")).toHaveAttribute("lang", "en");
});

test("L-02 the choice survives a reload, and signing out and in again", async ({ page }) => {
  const errors = collectPageErrors(page);
  await openEnglish(page, "/settings", () => expect(page.getByRole("heading", { name: "Settings", level: 1 })).toBeVisible());
  await page.getByRole("radio", { name: "中文" }).click();
  await expect(page.getByRole("heading", { name: "設定", level: 1 })).toBeVisible();

  await page.reload();
  await expect(page.getByRole("heading", { name: "設定", level: 1 })).toBeVisible();
  await expect(page.getByRole("link", { name: "即時動態" })).toBeVisible();
  expect(await page.evaluate(() => localStorage.getItem("mir.lang"))).toBe("zh-Hant");

  await page.getByRole("button", { name: "登出" }).click();
  await expect(page.getByLabel("帳號")).toBeVisible(); // the login page is Chinese too
  await expect(page.getByRole("button", { name: "登入" })).toBeVisible();
  await signInChinese(page);
  await expect(page.getByRole("link", { name: "即時動態" })).toBeVisible();

  // and the other way round
  await page.goto("/settings");
  await page.getByRole("radio", { name: "English" }).click();
  await page.reload();
  await expect(page.getByRole("heading", { name: "Settings", level: 1 })).toBeVisible();
  await page.getByRole("button", { name: "Sign out" }).click();
  await expect(page.getByLabel("Username")).toBeVisible();
  await signInEnglish(page);
  await expect(page.getByRole("link", { name: "Live Activity" })).toBeVisible();
  expect(errors).toEqual([]);
});

// ---------- L-06: a real error from the real backend ----------

test("L-06 a wrong password shows the English message in English and the Chinese one in Chinese", async ({ page }) => {
  await page.goto("/login");
  await signInEnglish(page, "definitely-not-the-password");
  await expect(page.getByRole("alert")).toHaveText(/Incorrect username or password/);
  await expect(page.getByRole("alert")).not.toHaveText(CJK);

  await page.addInitScript(() => localStorage.setItem("mir.lang", "zh-Hant"));
  await page.reload();
  await page.getByLabel("帳號").fill(seed.username);
  await page.getByLabel("密碼").fill("definitely-not-the-password");
  await page.getByRole("button", { name: "登入" }).click();
  await expect(page.getByRole("alert")).toHaveText("帳號或密碼錯誤");
});

// ---------- L-04: every page, English ----------

for (const entry of PAGES) {
  test(`L-04 ${entry.name} (${entry.path}) has no Chinese in the English interface`, async ({ page }) => {
    const errors = collectPageErrors(page);
    await openEnglish(page, entry.path, () => entry.ready(page));
    await page.waitForTimeout(400); // lists and counts arrive
    await expectEnglishInterface(page, entry.name, entry.extra);
    // the menu and the header on every page except the bare 404 / login pages
    if (entry.path !== "/no-such-page") {
      // the main menu by its name (the review page has a second nav, the pager)
      await expect(page.getByRole("navigation", { name: "Main menu" })).not.toContainText(CJK);
      await expect(page.getByRole("button", { name: "Sign out" })).toBeVisible();
    }
    expect(errors).toEqual([]);
  });
}

test("L-04 the data is not translated: Chinese report titles stay Chinese in the English interface", async ({ page }) => {
  await openEnglish(page, "/curate", () => expect(page.getByRole("heading", { level: 1 })).toContainText("Review & Classify"));
  await expect(page.getByRole("link", { name: /E2E 01 工業交換器市場規模報告/ })).toBeVisible();
});

// ---------- L-05: fixed values ----------

test("L-05 relevance and readers are shown in English, and the address keeps the Chinese values", async ({ page }) => {
  await openEnglish(page, "/curate", () => expect(page.getByRole("heading", { level: 1 })).toContainText("Review & Classify"));
  const first = page.getByTestId("curate-row").first();
  await expect(first).toBeVisible();
  await expect(page.getByTestId("curate-row").filter({ hasText: /\bHigh\b/ }).first()).toBeVisible();
  await expect(page.getByTestId("curate-row").filter({ hasText: /\bMedium\b/ }).first()).toBeVisible();
  await page.getByRole("checkbox", { name: /Low/ }).check();
  await expect(page).toHaveURL(/relevance=%E4%BD%8E|relevance=低/); // 低
  expect(decodeURIComponent(page.url())).not.toContain("Low");
  await page.reload();
  await expect(page.getByRole("checkbox", { name: /Low/ })).toBeChecked();
});

test("L-05 an old address with Chinese filter values opens in English with the same list", async ({ page }) => {
  await openEnglish(page, "/curate?relevance=低", () => expect(page.getByRole("heading", { level: 1 })).toContainText("Review & Classify"));
  await expect(page.getByRole("checkbox", { name: /Low/ })).toBeChecked();
  await expect(page.getByTestId("curate-row").first()).toBeVisible();
});

// ---------- L-10: phone width ----------

test.describe("L-10 English at 375px", () => {
  test.use({ viewport: { width: 375, height: 800 } });

  for (const entry of PAGES) {
    test(`L-10 ${entry.name} (${entry.path}) has no sideways scroll and no cut-off buttons`, async ({ page }) => {
      await openEnglish(page, entry.path, () => entry.ready(page));
      await page.waitForTimeout(500);
      const widths = await page.evaluate(() => ({ scroll: document.documentElement.scrollWidth, client: document.documentElement.clientWidth }));
      expect(widths.scroll, `${entry.path} scrollWidth ${widths.scroll} > clientWidth ${widths.client}`).toBeLessThanOrEqual(widths.client);
      const cut = await page.evaluate(() =>
        Array.from(document.querySelectorAll("button, [data-testid^=count-]"))
          .filter((el) => (el as HTMLElement).offsetParent !== null)
          .filter((el) => el.scrollWidth > el.clientWidth + 1)
          .map((el) => (el.textContent ?? "").trim().slice(0, 60)),
      );
      expect(cut, "buttons whose text is wider than the button").toEqual([]);
    });
  }
});

// ---------- L-13: formats ----------

test("L-13 English keeps the dollar sign and the 24-hour Taiwan time", async ({ page }) => {
  await openEnglish(page, "/settings", () => expect(page.getByRole("heading", { name: "Settings", level: 1 })).toBeVisible());
  await expect(page.locator("main")).toContainText("US$");
  await expect(page.locator("main")).not.toContainText(/\b(AM|PM)\b/);
  const text = (await page.locator("main").innerText()).replace(/\s+/g, " ");
  expect(text).not.toMatch(/\bJan(uary)?\b|\bFeb(ruary)?\b|\bMar(ch)?\b|\bDec(ember)?\b/);
});

// ---------- L-15 (notice in a frame) is in framed.spec.ts for Chinese; the English one needs the same fake site ----------

test("L-15 embedded by another site, a browser that chose English sees the English notice", async ({ page, baseURL }) => {
  const other = "http://other-site.example";
  const appUrl = new URL("/login", baseURL).href;
  await page.route(`${other}/**`, (route) =>
    route.fulfill({
      contentType: "text/html; charset=utf-8",
      body: `<!doctype html><html><body><iframe src="${appUrl}" width="900" height="600"></iframe></body></html>`,
    }),
  );
  // the choice lives in the app's own origin: set it there first, then embed
  await page.goto(appUrl);
  await page.evaluate(() => localStorage.setItem("mir.lang", "en"));
  // only now count API calls: the priming visit above (the app opened on its own) legitimately asks /api/auth/me
  const apiCalls: string[] = [];
  page.on("request", (r) => {
    if (new URL(r.url()).pathname.startsWith("/api/")) apiCalls.push(r.url());
  });
  await page.goto(`${other}/`);
  const frame = page.frameLocator("iframe");
  await expect(frame.locator("body")).not.toBeEmpty();
  await expect(frame.getByRole("link")).toBeVisible();
  const body = await frame.locator("body").innerText();
  expect(body).not.toMatch(CJK);
  expect(body.length).toBeGreaterThan(10);
  expect(apiCalls).toEqual([]);
});

// ---------- L-14: English font ----------

test("L-14 English uses the self-hosted Montserrat (Light text, SemiBold titles); Chinese does not", async ({ page }) => {
  const errors = collectPageErrors(page);
  await openEnglish(page, "/curate", () => expect(page.getByRole("heading", { level: 1 })).toContainText("Review & Classify"));
  await expect(page.locator("main .font-title.font-medium").first()).toBeVisible(); // the cards have loaded
  const english = await page.evaluate(async () => {
    await document.fonts.ready;
    const faces = Array.from(document.fonts).filter((f) => f.family.replace(/"/g, "") === "Montserrat");
    return {
      body: getComputedStyle(document.body).fontFamily,
      title: getComputedStyle(document.querySelector("main h1")!).fontFamily,
      titleWeight: getComputedStyle(document.querySelector("main h1")!).fontWeight,
      reportTitleWeight: getComputedStyle(document.querySelector("main .font-title.font-medium")!).fontWeight,
      menuWeight: getComputedStyle(document.querySelector("nav a")!).fontWeight,
      loaded: faces.filter((f) => f.status === "loaded").map((f) => f.weight).sort(),
      fontUrls: performance.getEntriesByType("resource").map((e) => e.name).filter((n) => /\.woff2(\?|$)/.test(n) && /montserrat/i.test(n)),
    };
  });
  expect(english.body).toMatch(/^"?Montserrat"?,/);
  expect(english.title).toMatch(/^"?Montserrat"?,/);
  expect([english.titleWeight, english.reportTitleWeight, english.menuWeight]).toEqual(["600", "600", "500"]);
  // both faces were really downloaded and used (the CSP did not block them): body text pulls Light, the title SemiBold
  expect(english.loaded).toEqual(["100 549", "550 900"]);
  expect(english.fontUrls.length).toBe(2);
  for (const url of english.fontUrls) expect(new URL(url).origin).toBe(new URL(page.url()).origin);

  await page.goto("/settings");
  await page.getByRole("radio", { name: "中文" }).click();
  await expect(page.locator("html")).toHaveAttribute("lang", "zh-Hant");
  await page.goto("/curate");
  await expect(page.getByRole("heading", { level: 1 })).toContainText("挑選");
  await expect(page.locator("main .font-title.font-medium").first()).toBeVisible();
  const chinese = await page.evaluate(() => ({
    body: getComputedStyle(document.body).fontFamily,
    reportTitleWeight: getComputedStyle(document.querySelector("main .font-title.font-medium")!).fontWeight,
  }));
  expect(chinese.body).not.toContain("Montserrat");
  expect(chinese.reportTitleWeight).toBe("500"); // Chinese report titles keep Noto Sans TC 500
  expect(errors).toEqual([]);
});
