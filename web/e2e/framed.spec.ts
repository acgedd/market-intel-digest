/**
 * docs/features/csp_proxy.feature C-06, C-07: inside another site's iframe the app shows only the notice;
 * opened directly it works as before. "Another site" is a fake origin served by page.route, so the iframe
 * (this app on 127.0.0.1) really is cross-origin.
 */
import { expect, test, type Page, type Request } from "@playwright/test";
import { collectPageErrors, login } from "./helpers";

// Chromium refuses to load 127.0.0.1 (the app under test) inside a page from a "public" site
// (net::ERR_BLOCKED_BY_LOCAL_NETWORK_ACCESS_CHECKS), so the iframe would never load here. The real site is
// public, where this check does not apply; turn it off for this file only. Other browsers ignore the flag.
test.use({ launchOptions: { args: ["--disable-features=LocalNetworkAccessChecks"] } });

const OTHER_SITE = "http://other-site.example";
// i18n: the frame may not see the language chosen in the top page (browsers partition storage in a cross-site iframe), then the
// notice falls back to English (D1). Either language is the notice.
const NOTICE = /這個頁面不能嵌入其他網站。|This page can't be embedded in other sites\./;

async function embed(page: Page, appUrl: string): Promise<Request[]> {
  const apiCalls: Request[] = [];
  page.on("request", (r) => {
    if (new URL(r.url()).pathname.startsWith("/api/")) apiCalls.push(r);
  });
  await page.route(`${OTHER_SITE}/**`, (route) =>
    route.fulfill({
      contentType: "text/html; charset=utf-8",
      body: `<!doctype html><html><body><h1>other site</h1><iframe src="${appUrl}" width="900" height="600"></iframe></body></html>`,
    }),
  );
  await page.goto(`${OTHER_SITE}/`);
  return apiCalls;
}

for (const path of ["/login", "/curate", "/reports/1"]) {
  test(`C-06 embedded by another site, ${path} shows only the notice and calls no /api/`, async ({ page, baseURL }) => {
    const appUrl = new URL(path, baseURL).href;
    const apiCalls = await embed(page, appUrl);
    const frame = page.frameLocator("iframe");
    await expect(frame.getByText(NOTICE)).toBeVisible();
    const link = frame.getByRole("link", { name: /開啟|Open this address/ });
    await expect(link).toHaveAttribute("href", appUrl);
    await expect(link).toHaveAttribute("target", "_blank");
    await expect(frame.getByLabel(/帳號|Username/)).toHaveCount(0);
    await expect(frame.getByLabel(/密碼|Password/)).toHaveCount(0);
    await expect(frame.getByRole("button")).toHaveCount(0);
    // give a late request a moment to show up
    await page.waitForTimeout(500);
    expect(apiCalls.map((r) => r.url())).toEqual([]);
  });
}

test("C-07 opened directly, the login page and then the curate page work as before (no notice)", async ({ page }) => {
  const errors = collectPageErrors(page);
  await page.goto("/curate");
  await expect(page.getByLabel("帳號")).toBeVisible();
  await expect(page.getByText(NOTICE)).toHaveCount(0);
  await login(page);
  await expect(page.getByRole("heading", { name: "挑選與歸類" })).toBeVisible();
  await expect(page.getByText(NOTICE)).toHaveCount(0);
  expect(errors).toEqual([]);
});
