import { render, screen, within } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { fpItem } from "../test/fullReportBSamples";
import { TEXT_EN, TEXT_ZH, fgCuration, fgItem } from "../test/fullReportCSamples";
import { frItem } from "../test/fullReportSamples";
import { firstCjkLine, uiText } from "../test/i18nKit";
import type { CurationListItem } from "../lib/types";
import { CHIP, CHIP_WARN } from "../lib/ui";
import { CurateCard } from "./CurateCard";

/**
 * full_report.feature part C, the card of a report that asks for personal data.
 *   download-pending-chip  待下載 / To download, warning chip, when the item is waiting for download
 *   skip-download-chip     不下載 / Skipped, plain chip, when the client marked it 不下載 (then no 待下載 chip)
 *   skip-download-toggle   the 不下載 button of the controls: only for a Full Report whose access is
 *                          需提供個人資料 and that has no saved PDF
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

describe("CurateCard: waiting for download", () => {
  it("FG-02 a Full Report that asks for personal data and has no PDF has the chips 需提供個人資料 and 待下載", () => {
    const card = renderCard(fgItem(1, "pending"));
    const chip = within(card).getByTestId("download-pending-chip");
    expect(chip).toHaveTextContent(new RegExp(`^${TEXT_ZH.pendingChip}$`));
    expect(chip).toHaveClass(...classes(CHIP_WARN));
    expect(chip).not.toHaveClass("bg-chip");
    expect(within(card).getByTestId("report-access-chip")).toHaveTextContent("需提供個人資料");
    expect(within(card).getByTestId("content-type-chip")).toHaveTextContent("Full Report");
    expect(within(card).queryByTestId("skip-download-chip")).toBeNull();
  });

  it("FG-02 its summary was written from the public page: the chip 僅網頁介紹 stays", () => {
    const card = renderCard(fgItem(1, "pending"));
    expect(within(card).getByTestId("summary-source-chip")).toHaveTextContent(/^僅網頁介紹$/);
    expect(card.textContent).not.toContain("全文");
  });

  it("FG-09 a report marked 不下載 has the plain chip 不下載 and no 待下載 chip", () => {
    const card = renderCard(fgItem(1, "skipped"));
    const chip = within(card).getByTestId("skip-download-chip");
    expect(chip).toHaveTextContent(new RegExp(`^${TEXT_ZH.skipChip}$`));
    expect(chip).toHaveClass(...classes(CHIP));
    expect(chip.className).not.toContain("warn");
    expect(within(card).queryByTestId("download-pending-chip")).toBeNull();
    expect(within(card).getByTestId("report-access-chip")).toHaveTextContent("需提供個人資料");
  });

  it.each([
    ["a Full Report with a free PDF", fpItem(1, "full_report", "report_pdf", "free", { download_pending: false, skip_download: false })],
    ["a Full Report whose access is not checked", fpItem(1, "full_report", "web_intro", "unknown", { download_pending: false, skip_download: false })],
    ["a Full Report whose PDF the client uploaded", fpItem(1, "full_report", "report_pdf", "form_required", { download_pending: false, skip_download: false, curation: fgCuration(1) })],
    ["a News report", fpItem(1, "news", null, null, { download_pending: false, skip_download: false })],
    ["a report without a type", fpItem(1, null, null, null, { download_pending: false, skip_download: false })],
    ["an item from a server that does not send the new fields", frItem(1, "full_report", "form_required")],
  ])("FG-02 %s has neither chip", (_name, item) => {
    const card = renderCard(item);
    expect(within(card).queryByTestId("download-pending-chip")).toBeNull();
    expect(within(card).queryByTestId("skip-download-chip")).toBeNull();
    expect(card.textContent).not.toContain(TEXT_ZH.pendingChip);
  });

  it("FG-10 while the uploaded PDF is being processed the report is not waiting any more: no 待下載 chip", () => {
    const card = renderCard(fgItem(1, "pending", { download_pending: false, has_pdf: true, report_upload_status: "processing" }));
    expect(within(card).queryByTestId("download-pending-chip")).toBeNull();
  });
});

describe("CurateCard: the 不下載 button", () => {
  it("FG-09 a waiting report has the button, not pressed", () => {
    const card = renderCard(fgItem(1, "pending"));
    const toggle = within(card).getByTestId("skip-download-toggle");
    expect(toggle.tagName).toBe("BUTTON");
    expect(toggle).toHaveTextContent(new RegExp(`^${TEXT_ZH.skipToggle}$`));
    expect(toggle).toHaveAttribute("aria-pressed", "false");
  });

  it("FG-09 a report marked 不下載 has the button pressed, so it can be taken back", () => {
    const card = renderCard(fgItem(1, "skipped"));
    expect(within(card).getByTestId("skip-download-toggle")).toHaveAttribute("aria-pressed", "true");
  });

  it.each([
    ["a Full Report that already has a PDF", fgItem(1, "pending", { download_pending: false, has_pdf: true, summary_source: "report_pdf" })],
    ["a Full Report with another access", fpItem(1, "full_report", "web_intro", "paid")],
    ["a News report", fpItem(1, "news", null)],
  ])("FG-09 %s has no 不下載 button", (_name, item) => {
    const card = renderCard(item);
    expect(within(card).queryByTestId("skip-download-toggle")).toBeNull();
  });
});

describe("CurateCard: English (part C)", () => {
  it("FG-25 the chips say To download and Skipped", () => {
    localStorage.setItem("mir.lang", "en");
    const labels: Record<string, string> = {};
    for (const state of ["pending", "skipped"] as const) {
      const { unmount } = render(
        <MemoryRouter>
          <CurateCard
            item={fgItem(1, state, ASCII)}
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
      const id = state === "pending" ? "download-pending-chip" : "skip-download-chip";
      labels[state] = (screen.getByTestId(id).textContent ?? "").trim();
      unmount();
    }
    expect(labels).toEqual({ pending: TEXT_EN.pendingChip, skipped: TEXT_EN.skipChip });
  });

  it("FG-25 the button says Skip download and the English card has no Chinese left", () => {
    localStorage.setItem("mir.lang", "en");
    const card = renderCard(fgItem(1, "pending", ASCII));
    expect(within(card).getByTestId("skip-download-toggle")).toHaveTextContent(new RegExp(`^${TEXT_EN.skipToggle}$`));
    expect(within(card).getByTestId("download-pending-chip")).toBeInTheDocument();
    expect(firstCjkLine(uiText(card).replace(/高/g, ""))).toBeNull();
  });
});
