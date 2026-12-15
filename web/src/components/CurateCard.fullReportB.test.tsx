import { render, screen, within } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { SOURCE_LABEL_EN, SOURCE_LABEL_ZH, fpItem } from "../test/fullReportBSamples";
import { frItem } from "../test/fullReportSamples";
import { firstCjkLine, uiText } from "../test/i18nKit";
import type { CurationListItem } from "../lib/types";
import { CHIP, CHIP_WARN } from "../lib/ui";
import { CurateCard } from "./CurateCard";

/**
 * full_report.feature part B, the card: what the summary was written from. Test id `summary-source-chip`, only when
 * the item's `summary_source` is not null: "report_pdf" = 全文 in the plain chip, "web_intro" = 僅網頁介紹 in the
 * warning chip. News, Short Article and reports without a summary look exactly as before.
 */

beforeEach(() => {
  vi.spyOn(console, "warn").mockImplementation(() => {});
  vi.spyOn(console, "error").mockImplementation(() => {});
});

function renderCard(item: CurationListItem) {
  render(
    <MemoryRouter>
      <CurateCard
        item={item}
        from="/curate"
        note={null}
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

const classes = (group: string) => group.split(" ");
const ASCII = { title: "Report", summary_preview: "Preview", readers: [], relevance_level: "高" };

describe("CurateCard summary source chip", () => {
  it("FP-17 a Full Report summarized from its PDF has the chip 全文 in the plain chip style", () => {
    const card = renderCard(fpItem(1, "full_report", "report_pdf", "free"));
    const chip = within(card).getByTestId("summary-source-chip");
    expect(chip).toHaveTextContent(/^全文$/);
    expect(chip).toHaveClass(...classes(CHIP));
    expect(chip.className).not.toContain("warn");
    // the chips of part A stay
    expect(within(card).getByTestId("content-type-chip")).toHaveTextContent("Full Report");
    expect(within(card).getByTestId("report-access-chip")).toHaveTextContent("免費下載");
  });

  it("FP-18 a Full Report summarized from the web page has the chip 僅網頁介紹 in the warning style", () => {
    const card = renderCard(fpItem(1, "full_report", "web_intro", "unknown"));
    const chip = within(card).getByTestId("summary-source-chip");
    expect(chip).toHaveTextContent(/^僅網頁介紹$/);
    expect(chip).toHaveClass(...classes(CHIP_WARN));
    expect(chip).not.toHaveClass("bg-chip");
  });

  it.each(["news", "short_article"] as const)("FP-18 a %s report has no summary source chip and its other chips are as before", (kind) => {
    const card = renderCard(fpItem(1, kind, null, null, { snippet_only: true }));
    expect(within(card).queryByTestId("summary-source-chip")).toBeNull();
    expect(within(card).getByTestId("content-type-chip")).toHaveClass(...classes(CHIP));
    expect(within(card).queryByTestId("report-access-chip")).toBeNull();
    // the label of a summary written from the search snippet is the one from before part B
    expect(card.querySelector('[data-badge="snippet_only"]')).toHaveTextContent("僅依搜尋摘要");
    expect(card.textContent).not.toContain("僅網頁介紹");
  });

  it("FP-18 a report without a type has no summary source chip", () => {
    const card = renderCard(fpItem(1, null, null));
    expect(within(card).queryByTestId("summary-source-chip")).toBeNull();
  });

  it("FP-18 an item from a server that does not send the new fields has no summary source chip", () => {
    const card = renderCard(frItem(1, "full_report", "unknown"));
    expect(within(card).queryByTestId("summary-source-chip")).toBeNull();
    expect(within(card).getByTestId("report-access-chip")).toHaveTextContent("未確認");
  });

  it("FP-19 a Full Report whose download failed shows 取得失敗 and 僅網頁介紹, never 全文", () => {
    const card = renderCard(fpItem(1, "full_report", "web_intro", "failed"));
    expect(within(card).getByTestId("report-access-chip")).toHaveTextContent("取得失敗");
    expect(within(card).getByTestId("summary-source-chip")).toHaveTextContent(/^僅網頁介紹$/);
    expect(card.textContent).not.toContain("全文");
  });

  it("FP-21 a saved PDF that was not read (too costly) still says 僅網頁介紹", () => {
    const card = renderCard(fpItem(1, "full_report", "web_intro", "free", { has_pdf: true }));
    expect(within(card).getByTestId("summary-source-chip")).toHaveTextContent(/^僅網頁介紹$/);
    expect(card.textContent).not.toContain("全文");
  });

  it("FP-22 a Full Report with a saved PDF and no summary yet has no chip: nothing says 全文", () => {
    const card = renderCard(
      fpItem(1, "full_report", null, "free", { has_pdf: true, summary_pending: true, summary_preview: null, newsletter_eligible: false }),
    );
    expect(within(card).queryByTestId("summary-source-chip")).toBeNull();
    expect(card.textContent).not.toContain("全文");
    expect(card.textContent).not.toContain("僅網頁介紹");
  });

  it("FP-30 in English the chip says Full text or Web intro only", () => {
    localStorage.setItem("mir.lang", "en");
    const labels: Record<string, string> = {};
    for (const source of ["report_pdf", "web_intro"] as const) {
      const { unmount } = render(
        <MemoryRouter>
          <CurateCard
            item={fpItem(1, "full_report", source, "free", ASCII)}
            from="/curate"
            note={null}
            onSaved={() => {}}
            onLateSaved={() => {}}
            onError={() => {}}
            onSaveStart={() => {}}
            onSaveEnd={() => {}}
          />
        </MemoryRouter>,
      );
      labels[source] = (screen.getByTestId("summary-source-chip").textContent ?? "").trim();
      unmount();
    }
    expect(labels).toEqual(SOURCE_LABEL_EN);
    expect(SOURCE_LABEL_ZH.report_pdf).toBe("全文"); // the Chinese pair the tests above use
  });

  it("FP-30 the English card with a summary source chip has no Chinese left", () => {
    localStorage.setItem("mir.lang", "en");
    const card = renderCard(fpItem(1, "full_report", "web_intro", "failed", ASCII));
    expect(firstCjkLine(uiText(card).replace(/高/g, ""))).toBeNull();
  });
});
