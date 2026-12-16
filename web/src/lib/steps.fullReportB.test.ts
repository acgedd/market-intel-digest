import { describe, expect, it } from "vitest";
import { CJK } from "../test/i18nContract";
import { en } from "./i18n/en";
import { zh } from "./i18n/zh";
import { translate } from "./i18n";
import { stepName } from "./steps";

/**
 * full_report.feature part B, the names the live activity page needs for the new step (FP-27, FP-30):
 *   activity rows of step `fullreport` (one per report) and `fullreport_run` (the whole batch) have a name;
 *   the pipeline step has the text `activity.pipeline_step.fullreport` and, for a skipped step, the name
 *   `activity.pipeline_name.fullreport`.
 * The catalogs are read as plain records so this file compiles before the keys exist.
 */

const ZH = zh as Record<string, string>;
const EN = en as Record<string, string>;
const inEnglish = (step: string) => stepName(step, (key) => translate(key, undefined, "en"));
const inChinese = (step: string) => stepName(step, (key) => translate(key, undefined, "zh-Hant"));

describe("step names of the full-report step", () => {
  it("FP-27 the row of one report is named 完整報告", () => {
    expect(inChinese("fullreport")).toBe("完整報告");
  });

  it("FP-27 the row of the whole batch has its own name that starts with 完整報告", () => {
    const name = inChinese("fullreport_run");
    expect(name).not.toBe("fullreport_run");
    expect(name.startsWith("完整報告")).toBe(true);
    expect(name).not.toBe(inChinese("fullreport"));
  });

  it("FP-27 the pipeline step has a text and a name in Chinese", () => {
    expect(ZH["activity.pipeline_step.fullreport"] ?? "").toContain("完整報告");
    expect(ZH["activity.pipeline_name.fullreport"]).toBe("完整報告");
  });

  it("FP-27 the two rows of the PDF check have names in both languages", () => {
    expect(inChinese("report_identity")).toBe("比對 PDF（AI）");
    expect(inChinese("report_identity_result")).toBe("比對 PDF 結果");
    expect(inEnglish("report_identity")).toBe("PDF check (AI)");
    expect(inEnglish("report_identity_result")).toBe("PDF check result");
  });

  it("FP-30 in English the new step is named Full reports", () => {
    expect(inEnglish("fullreport")).toBe("Full reports");
    const batch = inEnglish("fullreport_run");
    expect(batch.startsWith("Full reports")).toBe(true);
    expect(batch).not.toBe(inEnglish("fullreport"));
    expect(batch).not.toMatch(CJK);
  });

  it("FP-30 the pipeline step has a text and a name in English", () => {
    const text = EN["activity.pipeline_step.fullreport"] ?? "";
    expect(text).toContain("Full reports");
    expect(text).not.toMatch(CJK);
    expect(EN["activity.pipeline_name.fullreport"]).toBe("Full reports");
  });
});
