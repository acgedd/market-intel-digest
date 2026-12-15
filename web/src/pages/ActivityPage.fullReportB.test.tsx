import { screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { CJK, codedRow, json, openPage, quiet, stubStream } from "../test/i18nKit";

/**
 * full_report.feature part B, the live activity page (FP-27, FP-30): the rows of the new step (`fullreport` per
 * report, `fullreport_run` for the batch) show with a name like every other step, a failed download is an error
 * row, and the row of the pipeline step (`activity.pipeline_step.fullreport`) reads in the language chosen.
 */

beforeEach(() => {
  quiet();
  stubStream();
});
afterEach(() => vi.unstubAllGlobals());

type Row = ReturnType<typeof codedRow>;

async function openActivity(lang: "en" | "zh-Hant", items: Row[]) {
  await openPage("/activity", lang, () => screen.findAllByTestId("activity-row"), {
    "GET /api/activity": () => json(200, { items, page: 1, page_size: 100, total: items.length }),
  });
  return screen.getAllByTestId("activity-row");
}

const base = { keyword_id: null, result_count: null, kept_count: null };
const saved = (id: number) => codedRow(id, { ...base, step: "fullreport", source: "example.com", reason: "report_id=111 access=free" });
const failed = (id: number) =>
  codedRow(id, {
    ...base,
    step: "fullreport",
    source: "example.com",
    reason: "report_id=112 access=failed",
    status: "error",
    error: "HTTP 404: https://example.com/files/report.pdf",
  });
const batch = (id: number) => codedRow(id, { ...base, step: "fullreport_run", source: null, reason: "free=1 failed=1" });
const COUNTS = { free: 1, form_required: 0, paid: 0, failed: 1, unknown: 0, count: 2 };
const pipelineStep = (id: number, reason: string | null = "完整報告：免費下載 1、取得失敗 1") =>
  codedRow(id, {
    ...base,
    step: "pipeline_step",
    source: null,
    reason,
    reason_code: "activity.pipeline_step.fullreport",
    reason_params: { ...COUNTS },
  });
const skipped = (id: number) =>
  codedRow(id, {
    ...base,
    step: "pipeline_step",
    source: null,
    reason: "完整報告：已略過（沒有新報告）",
    reason_code: "activity.pipeline_step_skipped",
    reason_params: { step: "fullreport", why: "no_new" },
  });

describe("live activity: the full-report step", () => {
  it("FP-27 every report has a row named 完整報告, and the batch row has a name too", async () => {
    const [batchRow, failedRow, savedRow] = await openActivity("zh-Hant", [batch(3), failed(2), saved(1)]);
    expect(within(savedRow).getByTitle("fullreport")).toHaveTextContent(/^完整報告$/);
    expect(within(failedRow).getByTitle("fullreport")).toHaveTextContent(/^完整報告$/);
    expect(savedRow).toHaveTextContent("report_id=111 access=free");
    const batchName = within(batchRow).getByTitle("fullreport_run");
    expect(batchName).toHaveTextContent(/^完整報告/);
    expect(batchName.textContent).not.toBe("fullreport_run");
  });

  it("FP-27 a failed download is an error row that shows the reason", async () => {
    const [failedRow, savedRow] = await openActivity("zh-Hant", [failed(2), saved(1)]);
    expect(failedRow).toHaveAttribute("data-status", "error");
    expect(within(failedRow).getByTestId("activity-error")).toHaveTextContent("HTTP 404: https://example.com/files/report.pdf");
    expect(within(failedRow).getByText("錯誤")).toBeInTheDocument();
    expect(savedRow).toHaveAttribute("data-status", "ok");
    expect(within(savedRow).queryByTestId("activity-error")).toBeNull();
    expect(screen.getByTestId("error-toggle")).toHaveTextContent("目前畫面上有 1 筆錯誤");
  });

  it("FP-27 the row of the pipeline step shows its Chinese text (from the catalog when the row has no text of its own)", async () => {
    const [stepRow] = await openActivity("zh-Hant", [pipelineStep(1, null)]);
    expect(stepRow).toHaveTextContent("完整報告");
    expect(stepRow.textContent).not.toMatch(/\{\w+\}/);
  });

  it("FP-30 in English the rows of the new step are named Full reports and have no Chinese", async () => {
    const [batchRow, failedRow, savedRow] = await openActivity("en", [batch(3), failed(2), saved(1)]);
    expect(within(savedRow).getByTitle("fullreport")).toHaveTextContent(/^Full reports$/);
    expect(within(failedRow).getByTitle("fullreport")).toHaveTextContent(/^Full reports$/);
    expect(within(batchRow).getByTitle("fullreport_run")).toHaveTextContent(/^Full reports/);
    for (const row of [batchRow, failedRow, savedRow]) expect(row.textContent).not.toMatch(CJK);
  });

  it("FP-30 in English the row of the pipeline step says Full reports, with no Chinese and no empty placeholder", async () => {
    const [stepRow] = await openActivity("en", [pipelineStep(1)]);
    expect(stepRow).toHaveTextContent("Full reports");
    expect(stepRow.textContent).not.toMatch(CJK);
    expect(stepRow.textContent).not.toMatch(/\{\w+\}/);
    expect(stepRow.textContent).not.toContain("undefined");
  });

  it("FP-30 in English a skipped full-report step is named Full reports", async () => {
    const [stepRow] = await openActivity("en", [skipped(1)]);
    expect(stepRow).toHaveTextContent("Full reports: skipped (no new reports)");
    expect(stepRow.textContent).not.toMatch(CJK);
  });
});
