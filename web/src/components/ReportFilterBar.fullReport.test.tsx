import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { DEFAULT_CURATE_FILTERS } from "../lib/curateFilters";
import { ACCESS_LABEL_EN } from "../test/fullReportSamples";
import { FILTER_OPTIONS, firstCjkLine, uiText } from "../test/i18nKit";
import { OPTIONS } from "../test/samples";
import { ReportFilterBar } from "./ReportFilterBar";

/**
 * full_report.feature, the filter bar of the curation page: the type filter (FR-07, FR-06 「未判斷」), the access
 * filter (FR-09) and English (FR-19). Selects named 類型 / 取得方式 (Type / Access); the filter fields are
 * `contentType` and `access`.
 */

function renderBar(filters: Record<string, unknown> = {}, options: typeof OPTIONS = OPTIONS) {
  const onChange = vi.fn();
  const { container } = render(
    <ReportFilterBar
      filters={{ ...DEFAULT_CURATE_FILTERS, ...filters } as never}
      options={options}
      warning={null}
      onChange={onChange}
      onClear={() => {}}
      curate
    />,
  );
  return { onChange, container };
}

const optionsOf = (select: HTMLElement) =>
  Array.from((select as HTMLSelectElement).options).map((o) => [o.value, o.textContent]);

describe("filter bar: type", () => {
  it("FR-07 the type filter lists all, the three types and 未判斷, and starts on all", () => {
    renderBar();
    const select = screen.getByLabelText("類型");
    expect(optionsOf(select)).toEqual([
      ["", "全部"],
      ["full_report", "Full Report"],
      ["news", "News"],
      ["short_article", "Short Article"],
      ["none", "未判斷"],
    ]);
    expect(select).toHaveValue("");
  });

  it.each(["full_report", "news", "short_article", "none"])("FR-07 choosing %s reports only {contentType}", async (value) => {
    const { onChange } = renderBar();
    await userEvent.selectOptions(screen.getByLabelText("類型"), value);
    expect(onChange).toHaveBeenLastCalledWith({ contentType: value });
  });

  it("FR-07 the select shows the filter that is in the address, and 全部 clears it", async () => {
    const { onChange } = renderBar({ contentType: "full_report" });
    expect(screen.getByLabelText("類型")).toHaveValue("full_report");
    await userEvent.selectOptions(screen.getByLabelText("類型"), "");
    expect(onChange).toHaveBeenLastCalledWith({ contentType: null });
  });

  it("FR-06 the 未判斷 option is how a report without a type is found", () => {
    renderBar({ contentType: "none" });
    expect(screen.getByLabelText("類型")).toHaveValue("none");
    expect(screen.getByRole("option", { name: "未判斷" })).toBeInTheDocument();
  });
});

describe("filter bar: access", () => {
  it("FR-09 the access filter lists all and the five values in order, and starts on all", () => {
    renderBar();
    const select = screen.getByLabelText("取得方式");
    expect(optionsOf(select)).toEqual([
      ["", "全部"],
      ["free", "免費下載"],
      ["form_required", "需提供個人資料"],
      ["paid", "需付費"],
      ["failed", "取得失敗"],
      ["unknown", "未確認"],
    ]);
    expect(select).toHaveValue("");
  });

  it("FR-09 choosing 需提供個人資料 reports only {access}", async () => {
    const { onChange } = renderBar();
    await userEvent.selectOptions(screen.getByLabelText("取得方式"), "form_required");
    expect(onChange).toHaveBeenLastCalledWith({ access: "form_required" });
    await userEvent.selectOptions(screen.getByLabelText("取得方式"), "");
    expect(onChange).toHaveBeenLastCalledWith({ access: null });
  });

  it("FR-09 the select shows the access that is in the address", () => {
    renderBar({ access: "paid" });
    expect(screen.getByLabelText("取得方式")).toHaveValue("paid");
  });
});

describe("filter bar: English", () => {
  it("FR-19 the labels, the options and 全部 are English and no Chinese is left in the bar", () => {
    localStorage.setItem("mir.lang", "en");
    // the topic names of the sample options are Chinese data, so the English test uses the ASCII fixture of the i18n tests
    const { container } = renderBar({}, FILTER_OPTIONS as unknown as typeof OPTIONS);
    expect(optionsOf(screen.getByLabelText("Type"))).toEqual([
      ["", "All"],
      ["full_report", "Full Report"],
      ["news", "News"],
      ["short_article", "Short Article"],
      ["none", "Not classified"],
    ]);
    expect(optionsOf(screen.getByLabelText("Access")).slice(1)).toEqual([
      ["free", ACCESS_LABEL_EN.free],
      ["form_required", ACCESS_LABEL_EN.form_required],
      ["paid", ACCESS_LABEL_EN.paid],
      ["failed", ACCESS_LABEL_EN.failed],
      ["unknown", ACCESS_LABEL_EN.unknown],
    ]);
    expect(firstCjkLine(uiText(container))).toBeNull();
  });
});
