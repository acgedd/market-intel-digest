import { render, screen, within } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { curation, curationItem } from "../test/samples";
import type { CurationListItem } from "../lib/types";
import { CurateCard } from "./CurateCard";

/**
 * ui_curate.feature: one report as a card (UC-08, UC-10, UC-12, UC-13). The props are the ones the old table row had:
 * the report, where the list is (for the way back from the detail page), the 「不符合篩選」 note and the save callbacks.
 */

beforeEach(() => {
  vi.spyOn(console, "warn").mockImplementation(() => {});
  vi.spyOn(console, "error").mockImplementation(() => {});
});

function renderCard(item: CurationListItem, note: string | null = null) {
  render(
    <MemoryRouter>
      <CurateCard
        item={item}
        from="/curate?decision=undecided"
        note={note}
        onSaved={() => {}}
        onLateSaved={() => {}}
        onError={() => {}}
        onSaveStart={() => {}}
        onSaveEnd={() => {}}
      />
    </MemoryRouter>,
  );
  return screen.getByTestId("curate-row");
}

const FULL = curationItem(7, {
  title: "交換器報告",
  source_domain: "research.example.org",
  published_at: "2026-10-05",
  topic_ids: ["MT-08", "CP-02"],
  summary_preview: "這是摘要開頭",
  warnings: ["readers 格式錯誤，無法讀取", "第二條警告"],
  relevance_level: "高",
  primary_reader: "PM",
  readers: [
    { reader: "業務", score: 1, reason: "r" },
    { reader: "研發", score: 2, reason: "r" },
    { reader: "PM", score: 3, reason: "r" },
    { reader: "主管", score: 2, reason: "r" },
  ],
});

/** True when `a` comes before `b` in the document. */
const before = (a: Node, b: Node) => Boolean(a.compareDocumentPosition(b) & Node.DOCUMENT_POSITION_FOLLOWING);

describe("CurateCard (what is on the card)", () => {
  it("UC-08 the card is one article with the curate-row test id, not a table row", () => {
    const card = renderCard(FULL);
    expect(card.tagName).toBe("ARTICLE");
    expect(card.closest("table")).toBeNull();
    expect(card.querySelector("td, tr, th")).toBeNull();
  });

  it("UC-08 the upper part: title link, date, source and topics, summary preview, every warning, tags", () => {
    const card = renderCard(FULL);
    const link = within(card).getByRole("link", { name: "交換器報告" });
    expect(link).toHaveAttribute("href", "/reports/7");
    expect(within(card).getAllByRole("link")).toHaveLength(1); // the title is the only link
    expect(card).toHaveTextContent("2026-10-05");
    expect(card).toHaveTextContent("research.example.org · MT-08, CP-02");
    const summary = within(card).getByText("這是摘要開頭");
    expect(summary).toBeInTheDocument();
    const w1 = within(card).getByText("readers 格式錯誤，無法讀取");
    const w2 = within(card).getByText("第二條警告");
    expect(w1).toHaveClass("text-warn");
    expect(w2).toHaveClass("text-warn");
    expect(w1).not.toBe(w2); // one line each
    expect(within(card).getByText("高")).toBeInTheDocument();
    // order: title, source line, summary, warnings, tags
    expect(before(link, summary)).toBe(true);
    expect(before(summary, w1)).toBe(true);
    expect(before(w1, w2)).toBe(true);
    expect(before(w2, within(card).getByText("高"))).toBe(true);
  });

  it("UC-08 the lower part (after the upper part): reader scores, then the decision buttons and both selects", () => {
    const card = renderCard(FULL);
    const scores = within(card).getByTestId("reader-scores");
    expect(scores).toHaveTextContent("業務 1 · 研發 2 · PM 3 · 主管 2");
    const controls = within(card).getByTestId("curation-controls");
    for (const name of ["採用", "不採用", "未決定"]) expect(within(controls).getByRole("button", { name })).toBeInTheDocument();
    expect(within(controls).getByRole("combobox", { name: "文件庫" })).toBeInTheDocument();
    expect(within(controls).getByRole("combobox", { name: "子資料夾" })).toBeInTheDocument();
    expect(before(within(card).getByText("高"), scores)).toBe(true);
    expect(before(scores, controls)).toBe(true);
    expect(controls.contains(scores)).toBe(false);
    expect(scores.contains(controls)).toBe(false);
  });

  it("UC-08 the primary reader is bold and bright, the others are neither", () => {
    const card = renderCard(FULL);
    const scores = within(card).getByTestId("reader-scores");
    expect(within(scores).getByText("PM 3")).toHaveClass("font-semibold", "text-fg");
    for (const text of ["業務 1", "研發 2", "主管 2"]) {
      expect(within(scores).getByText(text)).not.toHaveClass("font-semibold");
      expect(within(scores).getByText(text)).not.toHaveClass("font-bold");
    }
    expect(scores.querySelector(".font-bold")).toBeNull();
  });

  it("UC-08 a card with no summary, no warnings and no date shows no empty lines or dashes between dots", () => {
    const card = renderCard(
      curationItem(5, { title: null, source_domain: null, published_at: null, topic_ids: [], summary_preview: null }),
    );
    expect(within(card).getByRole("link", { name: "（沒有標題）#5" })).toBeInTheDocument();
    expect(card).not.toHaveTextContent("· —");
  });

  it("UC-08 an excluded report cannot be adopted from its card", () => {
    const card = renderCard(curationItem(1, { status: "excluded" }));
    expect(within(card).getByRole("button", { name: "採用" })).toBeDisabled();
  });
});

describe("CurateCard (saved but no longer in the filter)", () => {
  it("UC-10 a card with a note stays, is faded to 85% and shows the note", () => {
    const card = renderCard(FULL, "已採用");
    expect(card).toHaveClass("opacity-85");
    expect(card).not.toHaveClass("opacity-60");
    expect(card).toHaveAttribute("data-off-filter", "true");
    const note = within(card).getByTestId("off-filter-note");
    expect(note).toHaveTextContent("已採用");
    expect(card).toHaveTextContent("不符合目前的篩選，換頁或重新整理後會消失");
    // the title and the controls are still there and usable
    expect(within(card).getByRole("link", { name: "交換器報告" })).toBeInTheDocument();
    expect(within(card).getByRole("button", { name: "未決定" })).toBeEnabled();
  });

  it("UC-10 the fade is on the card itself, not on one of its parts only", () => {
    const card = renderCard(FULL, "不採用");
    expect(card.className).toMatch(/\bopacity-85\b/);
    for (const part of [within(card).getByRole("link", { name: "交換器報告" }), within(card).getByTestId("reader-scores")]) {
      expect(part.className).not.toMatch(/\bopacity-/);
    }
  });

  it("UC-10 without a note there is no fade, no mark and no note", () => {
    const card = renderCard(FULL, null);
    expect(card).not.toHaveClass("opacity-85");
    expect(card).not.toHaveAttribute("data-off-filter");
    expect(within(card).queryByTestId("off-filter-note")).toBeNull();
  });

  it("UC-10 the note is a plain light tag (no border), like the other tags", () => {
    const card = renderCard(FULL, "已採用");
    const note = within(card).getByTestId("off-filter-note");
    expect(note).toHaveClass("bg-chip");
    expect(note.className).not.toMatch(/\bborder\b/);
  });
});

describe("CurateCard (narrow screens)", () => {
  it("UC-12 the title can break anywhere, so a long word with no spaces cannot push the card wider", () => {
    const card = renderCard(curationItem(3, { title: "A".repeat(120) }));
    const link = within(card).getByRole("link", { name: "A".repeat(120) });
    const breaking = link.closest(".break-words");
    expect(breaking, "the title or one of its parents has break-words").not.toBeNull();
    expect(card.contains(breaking)).toBe(true);
    // every parent between the title and the card may shrink (min-w-0) or is a block
    const shrinkable = link.closest(".min-w-0");
    expect(shrinkable, "the title or one of its parents has min-w-0").not.toBeNull();
  });

  it("UC-12 reader scores and the controls sit in a row that wraps, so they can fall onto separate lines", () => {
    const card = renderCard(FULL);
    const scores = within(card).getByTestId("reader-scores");
    const controls = within(card).getByTestId("curation-controls");
    const wrapper = scores.parentElement?.closest(".flex-wrap") ?? null;
    expect(wrapper, "a flex-wrap row holds the reader scores").not.toBeNull();
    expect(card.contains(wrapper)).toBe(true);
    expect(wrapper!.contains(controls)).toBe(true);
  });
});

describe("CurateCard (colours of the tags)", () => {
  const tag = (card: HTMLElement, text: string) => within(card).getByText(text);

  it("UC-13 「需人工確認」 is in the error colour", () => {
    const card = renderCard(curationItem(1, { needs_review: true }));
    expect(tag(card, "需人工確認")).toHaveClass("text-danger");
  });

  it("UC-13 「僅依搜尋摘要」 and 「內部購買，僅限內部使用」 are in the warning colour", () => {
    const card = renderCard(
      curationItem(1, { snippet_only: true, curation: curation(1, { internal_only: true }) }),
    );
    expect(tag(card, "僅依搜尋摘要")).toHaveClass("text-warn");
    expect(tag(card, "內部購買，僅限內部使用")).toHaveClass("text-warn");
  });

  it("UC-13 the quiet statuses are all the plain light grey tag", () => {
    const card = renderCard(
      curationItem(1, {
        duplicate_of: 5,
        content_insufficient: true,
        status: "excluded",
        summary_pending: true,
        newsletter_eligible: true,
        source_type: "upload",
        relevance_level: "低",
      }),
    );
    for (const text of ["近似重複", "內容不足", "已排除", "待摘要", "可用於電子報", "AI 判斷相關度低"]) {
      const el = tag(card, text);
      expect(el, text).toHaveClass("bg-chip");
      expect(el.className, text).not.toMatch(/\btext-(danger|warn|sage|sand)\b/);
    }
  });

  it("UC-13 no tag has a border", () => {
    const card = renderCard(
      curationItem(1, {
        needs_review: true,
        snippet_only: true,
        duplicate_of: 5,
        newsletter_eligible: true,
        curation: curation(1, { internal_only: true }),
      }),
    );
    for (const text of ["需人工確認", "僅依搜尋摘要", "近似重複", "可用於電子報", "內部購買，僅限內部使用", "高"]) {
      expect(tag(card, text).className, text).not.toMatch(/\bborder\b/);
    }
  });

  it("UC-13 relevance 高 is sage green, 中 is warm sand, and only those two", () => {
    const high = renderCard(curationItem(1, { relevance_level: "高" }));
    expect(tag(high, "高")).toHaveClass("text-sage", "bg-sage/14");
    expect(tag(high, "高").className).not.toMatch(/\btext-sand\b/);
  });

  it("UC-13 relevance 中 is warm sand", () => {
    const mid = renderCard(curationItem(2, { relevance_level: "中" }));
    expect(tag(mid, "中")).toHaveClass("text-sand", "bg-sand/14");
    expect(tag(mid, "中").className).not.toMatch(/\btext-sage\b/);
  });

  it.each([
    ["低", "低"],
    ["無關", "無關"],
    [null, "未篩選"],
  ])("UC-13 relevance %s is the plain light grey tag", (level, text) => {
    const card = renderCard(curationItem(3, { relevance_level: level }));
    const el = tag(card, text);
    expect(el).toHaveClass("bg-chip");
    expect(el.className).not.toMatch(/\btext-(sage|sand|danger|warn)\b/);
    expect(el.className).not.toMatch(/\bbg-(sage|sand)/);
  });
});
