import { render, screen, within } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { ACCESS_LABEL_EN, ACCESS_LABEL_ZH, TYPE_LABEL, frItem } from "../test/fullReportSamples";
import { firstCjkLine, uiText } from "../test/i18nKit";
import type { CurationListItem } from "../lib/types";
import { CurateCard } from "./CurateCard";

/**
 * full_report.feature, the card: no type chip for an old report (FR-06); the type chip is the plain chip and a Full
 * Report also has an access chip, warning colour for three of the five values (FR-10); English labels (FR-19).
 * Test ids: `content-type-chip`, `report-access-chip`. Plain chip = bg-chip, warning chip = bg-warn-base/16 text-warn.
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

const before = (a: Node, b: Node) => Boolean(a.compareDocumentPosition(b) & Node.DOCUMENT_POSITION_FOLLOWING);

describe("CurateCard type and access chips", () => {
  it("FR-06 a report without a type has no type chip and no access chip", () => {
    const card = renderCard(frItem(1, null));
    expect(within(card).queryByTestId("content-type-chip")).toBeNull();
    expect(within(card).queryByTestId("report-access-chip")).toBeNull();
  });

  it.each(["full_report", "news", "short_article"] as const)("FR-10 a %s report has a type chip in the plain chip style", (kind) => {
    const card = renderCard(frItem(1, kind));
    const chip = within(card).getByTestId("content-type-chip");
    expect(chip).toHaveTextContent(TYPE_LABEL[kind]);
    expect(chip).toHaveClass("bg-chip", "text-fg");
    expect(chip.className).not.toContain("warn");
  });

  it.each(["news", "short_article"] as const)("FR-10 a %s report has no access chip", (kind) => {
    const card = renderCard(frItem(1, kind));
    expect(within(card).queryByTestId("report-access-chip")).toBeNull();
  });

  it.each([
    ["free", false],
    ["unknown", false],
    ["form_required", true],
    ["paid", true],
    ["failed", true],
  ] as const)("FR-10 a Full Report with access %s: label, and the warning colour is %s", (access, warn) => {
    const card = renderCard(frItem(1, "full_report", access));
    const chip = within(card).getByTestId("report-access-chip");
    expect(chip).toHaveTextContent(ACCESS_LABEL_ZH[access]);
    if (warn) {
      expect(chip).toHaveClass("bg-warn-base/16", "text-warn");
      expect(chip).not.toHaveClass("bg-chip");
    } else {
      expect(chip).toHaveClass("bg-chip", "text-fg");
      expect(chip.className).not.toContain("warn");
    }
    // the type chip next to it stays the plain chip
    expect(within(card).getByTestId("content-type-chip")).toHaveClass("bg-chip");
  });

  it("FR-10 a Full Report whose access was never checked shows 未確認; the type chip comes before the access chip", () => {
    const card = renderCard(frItem(1, "full_report"));
    const type = within(card).getByTestId("content-type-chip");
    const access = within(card).getByTestId("report-access-chip");
    expect(access).toHaveTextContent("未確認");
    expect(before(type, access)).toBe(true);
  });

  it("FR-10 the chips follow the effective value of the saved state: a manual type shows at once", () => {
    const card = renderCard(frItem(1, "full_report", "paid"));
    expect(within(card).getByTestId("content-type-chip")).toHaveTextContent("Full Report");
    expect(within(card).getByTestId("report-access-chip")).toHaveTextContent("需付費");
  });

  it("FR-19 in English the type chip and the access chips use the English words and no Chinese is left", () => {
    localStorage.setItem("mir.lang", "en");
    const labels: Record<string, string> = {};
    for (const access of Object.keys(ACCESS_LABEL_EN) as (keyof typeof ACCESS_LABEL_EN)[]) {
      const { unmount } = render(
        <MemoryRouter>
          <CurateCard
            item={frItem(1, "full_report", access, { title: "Report", summary_preview: "Preview", readers: [], relevance_level: "高" })}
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
      labels[access] = screen.getByTestId("report-access-chip").textContent ?? "";
      expect(screen.getByTestId("content-type-chip")).toHaveTextContent("Full Report");
      unmount();
    }
    expect(labels).toEqual(ACCESS_LABEL_EN);
  });

  it("FR-19 the English card has no Chinese in the chips or the controls of the type and access", () => {
    localStorage.setItem("mir.lang", "en");
    const card = renderCard(
      frItem(1, "full_report", "form_required", { title: "Report", summary_preview: "Preview", readers: [], relevance_level: "高" }),
    );
    expect(firstCjkLine(uiText(card).replace(/高/g, ""))).toBeNull();
  });
});
