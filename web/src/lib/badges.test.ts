import { describe, expect, it } from "vitest";
import { curation, listItem } from "../test/samples";
import { zh } from "./i18n/zh";
import { curationBadges, reportBadges } from "./badges";

const labels = (change: Parameters<typeof listItem>[1]) =>
  reportBadges(listItem(1, { newsletter_eligible: false, ...change })).map((b) => zh[b.labelKey]);

describe("reportBadges", () => {
  it("one label per flag", () => {
    expect(labels({})).toEqual([]);
    expect(labels({ needs_review: true })).toEqual(["需人工確認"]);
    expect(labels({ snippet_only: true })).toEqual(["僅依搜尋摘要"]);
    expect(labels({ duplicate_of: 7 })).toEqual(["近似重複"]);
    expect(labels({ content_insufficient: true })).toEqual(["內容不足"]);
    expect(labels({ status: "excluded" })).toEqual(["已排除"]);
    expect(labels({ summary_pending: true })).toEqual(["待摘要"]);
    expect(labels({ newsletter_eligible: true })).toEqual(["可用於電子報"]);
  });

  it("duplicate_of 0 is still a duplicate; several flags keep a fixed order", () => {
    expect(labels({ duplicate_of: 0 })).toEqual(["近似重複"]);
    expect(labels({ snippet_only: true, needs_review: true, content_insufficient: true })).toEqual([
      "需人工確認",
      "僅依搜尋摘要",
      "內容不足",
    ]);
  });

  it("tones: needs review red, snippet only orange", () => {
    const b = reportBadges(listItem(1, { needs_review: true, snippet_only: true, newsletter_eligible: false }));
    expect(b.map((x) => x.tone)).toEqual(["red", "orange"]);
  });
});

describe("curationBadges", () => {
  const item = (internalOnly: boolean, change: Parameters<typeof listItem>[1] = {}) => ({
    ...listItem(1, { newsletter_eligible: false, ...change }),
    curation: curation(1, { internal_only: internalOnly }),
  });

  it("U-03 is the ordinary labels, plus 內部購買，僅限內部使用 (last) only for internal-only reports", () => {
    expect(curationBadges(item(false)).map((b) => zh[b.labelKey])).toEqual([]);
    expect(curationBadges(item(true)).map((b) => zh[b.labelKey])).toEqual(["內部購買，僅限內部使用"]);
    expect(curationBadges(item(true, { status: "excluded", needs_review: true })).map((b) => zh[b.labelKey])).toEqual([
      "需人工確認",
      "已排除",
      "內部購買，僅限內部使用",
    ]);
  });
});
