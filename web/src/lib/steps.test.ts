import { describe, expect, it } from "vitest";
import { STEP_NAMES, stepName } from "./steps";

describe("stepName", () => {
  it("has a Chinese name for every s21 step and the steps added with it", () => {
    expect(stepName("curate_decision")).toBe("挑選");
    expect(stepName("curate_classify")).toBe("改分類");
    expect(stepName("export")).toBe("匯出");
    expect(stepName("db_migrate")).toBe("資料庫升級");
    expect(stepName("summarize_en_result")).toBe("英文版摘要");
    expect(stepName("summarize_en")).toBe("英文版摘要（AI 呼叫）");
  });

  it("keeps the existing names and shows unknown steps with their own name", () => {
    expect(stepName("search")).toBe("搜尋");
    expect(stepName("api_error")).toBe("API 錯誤");
    expect(stepName("something_new")).toBe("something_new");
  });

  it("no name is empty", () => {
    for (const [step, name] of Object.entries(STEP_NAMES)) expect(name.trim(), step).not.toBe("");
  });
});
