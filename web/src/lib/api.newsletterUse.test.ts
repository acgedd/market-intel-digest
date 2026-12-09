import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { installFetch, json } from "../test/fakeFetch";
import * as api from "./api";

/**
 * 「已用於電子報」 (NU-11, NU-14): api.returnToNewsletter(reportId) is the one place the page calls the add-back route
 * (docs/planning/newsletter_used_plan.md section 5): PUT /api/reports/{id}/newsletter-use with {"returned": true}, the
 * X-MIR-Request header. The 30 second limit of every save is tested through the page (NewsletterPage.used.test.tsx).
 */

type ReturnToNewsletter = (reportId: number, signal?: AbortSignal) => Promise<{ report_id: number; newsletter_used: null }>;
const returnToNewsletter = (...args: Parameters<ReturnToNewsletter>) => {
  const fn = (api as unknown as Record<string, unknown>).returnToNewsletter;
  if (typeof fn !== "function") throw new Error("api.returnToNewsletter does not exist yet");
  return (fn as ReturnToNewsletter)(...args);
};

beforeEach(() => {
  vi.spyOn(console, "warn").mockImplementation(() => {});
  vi.spyOn(console, "error").mockImplementation(() => {});
});
afterEach(() => {
  vi.unstubAllGlobals();
});

describe("api.returnToNewsletter", () => {
  it("NU-11 sends PUT /api/reports/{id}/newsletter-use with {returned: true} and X-MIR-Request, and returns the answer", async () => {
    const calls = installFetch({
      "PUT /api/reports/12/newsletter-use": () => json(200, { report_id: 12, newsletter_used: null }),
    });
    await expect(returnToNewsletter(12)).resolves.toEqual({ report_id: 12, newsletter_used: null });
    expect(calls).toHaveLength(1);
    const { init, url } = calls[0];
    expect(url.pathname).toBe("/api/reports/12/newsletter-use");
    expect(init.method).toBe("PUT");
    expect(JSON.parse(String(init.body))).toEqual({ returned: true });
    const headers = new Headers(init.headers);
    expect(headers.get("X-MIR-Request")).toBe("1");
    expect(headers.get("Content-Type")).toContain("application/json");
  });

  it("NU-14 a failed request is an ApiError with the status (the page shows it on the row)", async () => {
    installFetch({ "PUT /api/reports/12/newsletter-use": () => json(404, { detail: "找不到這篇報告", code: "report.not_found" }) });
    await expect(returnToNewsletter(12)).rejects.toMatchObject({ status: 404 });
  });
});
