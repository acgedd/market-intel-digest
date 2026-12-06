// Called by verify_deploy_bundle.py --browser: uses the built pages in headless Chromium against a
// running server in web mode and fails on any Content-Security-Policy violation or console error.
// The test account comes from VERIFY_USER / VERIFY_PASSWORD (random, made at run time).
import { createRequire } from "node:module";

const { chromium } = createRequire(new URL("../web/package.json", import.meta.url))("@playwright/test");
const base = process.argv[2];
const { VERIFY_USER: user, VERIFY_PASSWORD: password } = process.env;
if (!base || !user || !password) {
  console.error("usage: VERIFY_USER=.. VERIFY_PASSWORD=.. node verify_csp_browser.mjs http://127.0.0.1:8100");
  process.exit(2);
}

const browser = await chromium.launch();
const problems = [];

/** A named check. Ids like C-04 are scenarios of docs/features/csp_proxy.feature (tests/test_csp_coverage.py). */
async function step(name, run) {
  try {
    await run();
  } catch (error) {
    problems.push(`${name}: ${error.name}: ${error.message}`);
  }
}
// i18n (docs/planning/i18n_plan.md 3.4): a fresh browser starts in English (D1). These checks match the Chinese
// interface, so every context starts in zh-Hant; one step at the end checks the English interface under the CSP.
const zhState = { cookies: [], origins: [{ origin: base, localStorage: [{ name: "mir.lang", value: "zh-Hant" }] }] };
try {
  const page = await (await browser.newContext({ storageState: zhState })).newPage();
  await page.exposeFunction("reportViolation", (text) => problems.push(`CSP: ${text}`));
  await page.addInitScript(() => {
    document.addEventListener("securitypolicyviolation", (e) =>
      window.reportViolation(`${e.violatedDirective} ${e.blockedURI}`));
  });
  page.on("pageerror", (error) => problems.push(`page error: ${error.message}`));
  // The 401 before login is expected (the app asks /api/auth/me); the browser logs it as a failed load.
  page.on("console", (m) => {
    if (m.type() === "error" && !m.text().includes("401")) problems.push(`console: ${m.text()}`);
  });

  await page.goto(`${base}/reports`);
  await page.waitForURL(/\/login/);
  await page.locator('input[autocomplete="username"]').fill(user);
  await page.locator('input[autocomplete="current-password"]').fill(password);
  await page.locator('button[type="submit"]').click();
  await page.waitForURL(`${base}/reports`);
  await page.getByRole("link", { name: /E2E 01/ }).first().waitFor();
  console.log("  登入頁可用，登入後看到報告清單");

  await page.getByRole("link", { name: /E2E 01/ }).first().click();
  await page.waitForURL(/\/reports\/1$/);
  await page.getByText("12.5 億美元", { exact: false }).first().waitFor();
  await page.reload();
  await page.getByText("12.5 億美元", { exact: false }).first().waitFor();
  console.log("  報告詳細可用；直接重新整理 /reports/1 也可用");

  const styled = await page.evaluate(() => getComputedStyle(document.body).backgroundColor);
  if (styled === "rgba(0, 0, 0, 0)") problems.push("樣式沒有套用（CSS 被擋或沒載入）");

  await step("M-15 pressing 採用 under the real CSP shows the success toast, with no CSP violation", async () => {
    // docs/features/motion.feature M-15: the toast, the check and the card motion set styles from script only
    // (never a <style> element or a style attribute in the markup), so style-src 'self' must hold.
    await page.goto(`${base}/curate`);
    const card = page.locator('[data-testid="curation-controls"]').first();
    await card.waitFor();
    const adopt = card.getByRole("button", { name: "採用", exact: true });
    const undecided = card.getByRole("button", { name: "未決定", exact: true });
    const wasAdopted = (await adopt.getAttribute("aria-pressed")) === "true";
    await (wasAdopted ? undecided : adopt).click();
    await page.locator('[data-testid="toast"]').filter({ hasText: wasAdopted ? "已改回未決定" : "已採用" }).waitFor();
    await card.getByTestId("saved-tick").waitFor({ state: "attached" });
    await (wasAdopted ? adopt : undecided).click(); // put the report back as it was
    await page.locator('[data-testid="toast"]').filter({ hasText: wasAdopted ? "已採用" : "已改回未決定" }).waitFor();
    console.log("  M-15：在 CSP 下按採用，出現通知與勾，沒有 CSP 違規");
  });

  await page.goto(`${base}/activity`);
  await page.getByText("已連線", { exact: false }).first().waitFor();
  console.log("  即時動態顯示「已連線」");

  await page.getByRole("button", { name: "登出" }).click();
  await page.waitForURL(`${base}/login`);
  console.log("  登出回到登入頁");

  await step("C-04 the proxy swaps the CSP header for frame-ancestors *: the page still enforces its own CSP", async () => {
    // docs/features/csp_proxy.feature C-04. The public proxy (Agent37) answers pages with only
    // "Content-Security-Policy: frame-ancestors *"; here the browser rewrites every page response the same way.
    const context = await browser.newContext({ storageState: zhState });
    const proxied = await context.newPage();
    const blocked = []; // violations this step causes on purpose (the injected scripts below)
    let expectViolations = false;
    await proxied.exposeFunction("reportViolation", (text) =>
      (expectViolations ? blocked : problems).push(`CSP (proxy): ${text}`));
    await proxied.addInitScript(() => {
      document.addEventListener("securitypolicyviolation", (e) =>
        window.reportViolation(`${e.violatedDirective} ${e.blockedURI}`));
    });
    proxied.on("pageerror", (error) => problems.push(`page error (proxy): ${error.message}`));
    proxied.on("console", (m) => {
      if (m.type() === "error" && !m.text().includes("401") && !expectViolations)
        problems.push(`console (proxy): ${m.text()}`);
    });
    await proxied.route("**/*", async (route) => {
      if (route.request().resourceType() !== "document") return route.continue();
      const response = await route.fetch();
      const headers = { ...response.headers(), "content-security-policy": "frame-ancestors *" };
      await route.fulfill({ response, headers });
    });

    await proxied.goto(`${base}/curate`);
    await proxied.waitForURL(/\/login/);
    await proxied.locator('input[autocomplete="username"]').fill(user);
    await proxied.locator('input[autocomplete="current-password"]').fill(password);
    await proxied.locator('button[type="submit"]').click();
    await proxied.waitForURL(`${base}/curate`);
    await proxied.getByRole("heading", { name: "挑選與歸類" }).waitFor();
    const styled = await proxied.evaluate(() => getComputedStyle(document.body).backgroundColor);
    if (styled === "rgba(0, 0, 0, 0)") problems.push("C-04：代理換掉 CSP 後樣式沒有套用");
    await proxied.goto(`${base}/reports/1`);
    await proxied.getByText("12.5 億美元", { exact: false }).first().waitFor();
    await proxied.goto(`${base}/activity`);
    await proxied.getByText("已連線", { exact: false }).first().waitFor();
    console.log("  C-04：代理換掉 CSP 標頭時，挑選頁、報告詳細、即時動態照常，沒有 CSP 違規");

    // the page's own CSP (the meta) must still block an inline script and a script from another site
    expectViolations = true;
    const ran = await proxied.evaluate(async () => {
      const inline = document.createElement("script");
      inline.textContent = "window.__mirInlineRan = true;";
      document.head.appendChild(inline);
      const outside = document.createElement("script");
      outside.src = "https://scripts.example.invalid/x.js";
      document.head.appendChild(outside);
      await new Promise((resolve) => setTimeout(resolve, 300));
      return window.__mirInlineRan === true;
    });
    await proxied.waitForTimeout(200);
    expectViolations = false;
    if (ran) problems.push("C-04：代理換掉 CSP 標頭後，插入的行內程式竟然執行了（網頁的 CSP meta 沒有生效）");
    const inlineBlocked = blocked.some((text) => text.includes("script-src") && text.includes("inline"));
    const outsideBlocked = blocked.some((text) => text.includes("script-src") && text.includes("scripts.example.invalid"));
    if (!inlineBlocked || !outsideBlocked)
      problems.push(`C-04：插入的程式沒有全部被 script-src 擋下（行內 ${inlineBlocked}、外站 ${outsideBlocked}；看到：${blocked.join("；") || "沒有任何違規"}）`);
    else console.log("  C-04：插入的行內程式與外站程式都被網頁的 CSP 擋下");
    await context.close();
  });

  await step("L-03 a fresh browser gets the English interface, and it works under the CSP", async () => {
    const context = await browser.newContext(); // nothing stored: English (D1)
    const en = await context.newPage();
    await en.exposeFunction("reportViolation", (text) => problems.push(`CSP (English): ${text}`));
    await en.addInitScript(() => {
      document.addEventListener("securitypolicyviolation", (e) =>
        window.reportViolation(`${e.violatedDirective} ${e.blockedURI}`));
    });
    en.on("pageerror", (error) => problems.push(`page error (English): ${error.message}`));
    en.on("console", (m) => {
      if (m.type() === "error" && !m.text().includes("401")) problems.push(`console (English): ${m.text()}`);
    });
    await en.goto(`${base}/curate`);
    await en.waitForURL(/\/login/);
    await en.locator('input[autocomplete="username"]').fill(user);
    await en.locator('input[autocomplete="current-password"]').fill(password);
    await en.locator('button[type="submit"]').click();
    await en.waitForURL(`${base}/curate`);
    await en.getByRole("heading", { name: "Review & Classify" }).waitFor();
    await en.goto(`${base}/activity`);
    await en.getByText("Connected", { exact: false }).first().waitFor();
    const lang = await en.evaluate(() => document.documentElement.lang);
    if (lang !== "en") problems.push(`L-03：英文介面的 <html lang> 是 ${lang}，不是 en`);
    console.log("  L-03：新瀏覽器是英文介面，挑選頁與即時動態在 CSP 下照常");
    await context.close();
  });
} catch (error) {
  problems.push(`${error.name}: ${error.message}`);
} finally {
  await browser.close();
}

if (problems.length > 0) {
  console.error(problems.join("\n"));
  process.exit(1);
}
console.log("  沒有 CSP 違規，主控台沒有錯誤（登入前預期的 401 除外）");
