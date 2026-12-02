import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { DEFAULT_CURATE_FILTERS } from "../lib/curateFilters";
import { DEFAULT_FILTERS } from "../lib/reportFilters";
import { OPTIONS } from "../test/samples";
import { ReportFilterBar } from "./ReportFilterBar";

function renderBar(props: Partial<Parameters<typeof ReportFilterBar>[0]> = {}) {
  const onChange = vi.fn();
  const onClear = vi.fn();
  const element = (extra: Partial<Parameters<typeof ReportFilterBar>[0]> = {}) => (
    <ReportFilterBar
      filters={DEFAULT_FILTERS}
      options={OPTIONS}
      warning={null}
      onChange={onChange}
      onClear={onClear}
      {...props}
      {...extra}
    />
  );
  const { rerender } = render(element());
  return { onChange, onClear, rerender: (extra: Partial<Parameters<typeof ReportFilterBar>[0]>) => rerender(element(extra)) };
}

describe("ReportFilterBar (ordinary, without curate)", () => {
  it("has no 決定 or 文件庫 filter, and the category filter is called 類別", () => {
    renderBar();
    expect(screen.queryByLabelText("決定")).toBeNull();
    expect(screen.queryByLabelText("文件庫")).toBeNull();
    expect(screen.getByLabelText("類別")).toBeInTheDocument();
    expect(screen.queryByLabelText("子資料夾")).toBeNull();
  });

  it("shows the ordinary filters with the default values", () => {
    renderBar();
    expect(screen.getByLabelText("相關度：高")).toBeChecked();
    expect(screen.getByLabelText("相關度：中")).toBeChecked();
    expect(screen.getByLabelText("相關度：低")).not.toBeChecked();
    expect(screen.getByLabelText("主題")).toHaveValue("");
    expect(screen.getByLabelText("主要讀者")).toHaveValue("");
    expect(screen.getByLabelText("日期依據")).toHaveValue("published");
    expect(screen.getByLabelText("摘要")).toHaveValue("");
    expect(screen.getByLabelText("也顯示排除、近似重複、內容不足")).not.toBeChecked();
  });

  it("ignores decision and library even if the filters object has them (curate is off)", () => {
    renderBar({ filters: { ...DEFAULT_CURATE_FILTERS, decision: "adopted" } });
    expect(screen.queryByLabelText("決定")).toBeNull();
    expect(screen.queryByLabelText("文件庫")).toBeNull();
  });

  it("reports ordinary changes only with the fields that changed", async () => {
    const { onChange, onClear } = renderBar();
    await userEvent.click(screen.getByLabelText("相關度：低"));
    expect(onChange).toHaveBeenLastCalledWith({ relevance: ["高", "中", "低"] });
    await userEvent.selectOptions(screen.getByLabelText("類別"), "Technology");
    expect(onChange).toHaveBeenLastCalledWith({ category: "Technology" });
    await userEvent.selectOptions(screen.getByLabelText("主要讀者"), "PM");
    expect(onChange).toHaveBeenLastCalledWith({ reader: "PM" });
    await userEvent.click(screen.getByLabelText("也顯示排除、近似重複、內容不足"));
    expect(onChange).toHaveBeenLastCalledWith({ hidden: true });
    await userEvent.click(screen.getByRole("button", { name: "清除篩選" }));
    expect(onClear).toHaveBeenCalledTimes(1);
    for (const [change] of onChange.mock.calls) {
      expect(Object.keys(change)).not.toContain("decision");
      expect(Object.keys(change)).not.toContain("library");
    }
  });

  it("the controlled checkboxes have autocomplete off", () => {
    renderBar();
    for (const level of ["高", "中", "低", "無關"]) {
      expect(screen.getByLabelText(`相關度：${level}`)).toHaveAttribute("autocomplete", "off");
    }
    expect(screen.getByLabelText("也顯示排除、近似重複、內容不足")).toHaveAttribute("autocomplete", "off");
  });

  it("a checkbox whose value changed is a new DOM node (key); an unchanged one stays the same node", () => {
    const { rerender } = renderBar();
    const high = screen.getByLabelText("相關度：高");
    const low = screen.getByLabelText("相關度：低");
    const none = screen.getByLabelText("相關度：無關");
    const hidden = screen.getByLabelText("也顯示排除、近似重複、內容不足");
    expect(low).not.toBeChecked();
    expect(hidden).not.toBeChecked();

    rerender({ filters: { ...DEFAULT_FILTERS, relevance: ["高", "低"], hidden: true } });
    const low2 = screen.getByLabelText("相關度：低");
    const hidden2 = screen.getByLabelText("也顯示排除、近似重複、內容不足");
    expect(low2).not.toBe(low);
    expect(low2).toBeChecked();
    expect(hidden2).not.toBe(hidden);
    expect(hidden2).toBeChecked();
    // 中 was turned off: re-created and unticked; 高 and 無關 did not change: same nodes.
    expect(screen.getByLabelText("相關度：中")).not.toBeChecked();
    expect(screen.getByLabelText("相關度：高")).toBe(high);
    expect(screen.getByLabelText("相關度：無關")).toBe(none);

    // The URL goes back to "any": every box that was ticked is re-created and unticked.
    rerender({ filters: { ...DEFAULT_FILTERS, relevance: "any", hidden: false } });
    expect(screen.getByLabelText("相關度：高")).not.toBe(high);
    expect(screen.getByLabelText("相關度：高")).not.toBeChecked();
    expect(screen.getByLabelText("相關度：低")).not.toBe(low2);
    expect(screen.getByLabelText("也顯示排除、近似重複、內容不足")).not.toBe(hidden2);
    expect(screen.getByLabelText("也顯示排除、近似重複、內容不足")).not.toBeChecked();
  });

  it("shows the options warning and a bad source domain", async () => {
    const { onChange } = renderBar({ warning: "篩選選項載入失敗" });
    expect(screen.getByRole("status")).toHaveTextContent("篩選選項載入失敗");
    const input = screen.getByLabelText("來源網域");
    await userEvent.type(input, "not a domain{Enter}");
    expect(screen.getByText("來源網域格式不對")).toBeInTheDocument();
    expect(onChange).not.toHaveBeenCalled();
    await userEvent.clear(input);
    await userEvent.type(input, "Example.com{Enter}");
    expect(onChange).toHaveBeenCalledWith({ source: "example.com" });
  });
});

describe("ReportFilterBar (curate)", () => {
  it("shows 決定 and 文件庫 with all choices, defaulting to 全部", () => {
    renderBar({ filters: DEFAULT_CURATE_FILTERS, curate: true });
    const decision = screen.getByLabelText("決定");
    expect(decision).toHaveValue("");
    expect(Array.from((decision as HTMLSelectElement).options).map((o) => o.textContent)).toEqual([
      "全部",
      "未決定",
      "已採用",
      "不採用",
    ]);
    const library = screen.getByLabelText("文件庫");
    expect(library).toHaveValue("");
    expect(Array.from((library as HTMLSelectElement).options).map((o) => o.textContent)).toEqual([
      "全部",
      "Public source",
      "Internal Insight",
    ]);
  });

  it("shows the current decision and library", () => {
    renderBar({
      filters: { ...DEFAULT_CURATE_FILTERS, decision: "rejected", library: "Internal Insight" },
      curate: true,
    });
    expect(screen.getByLabelText("決定")).toHaveValue("rejected");
    expect(screen.getByLabelText("文件庫")).toHaveValue("Internal Insight");
  });

  it("reports a decision or library change, and 全部 as null", async () => {
    const { onChange } = renderBar({
      filters: { ...DEFAULT_CURATE_FILTERS, decision: "adopted", library: "Public source" },
      curate: true,
    });
    await userEvent.selectOptions(screen.getByLabelText("決定"), "undecided");
    expect(onChange).toHaveBeenLastCalledWith({ decision: "undecided" });
    await userEvent.selectOptions(screen.getByLabelText("決定"), "");
    expect(onChange).toHaveBeenLastCalledWith({ decision: null });
    await userEvent.selectOptions(screen.getByLabelText("文件庫"), "Internal Insight");
    expect(onChange).toHaveBeenLastCalledWith({ library: "Internal Insight" });
    await userEvent.selectOptions(screen.getByLabelText("文件庫"), "");
    expect(onChange).toHaveBeenLastCalledWith({ library: null });
  });

  it("categoryLabel renames the category filter (子資料夾 on the curation page)", () => {
    renderBar({ filters: DEFAULT_CURATE_FILTERS, curate: true, categoryLabel: "子資料夾" });
    expect(screen.getByLabelText("子資料夾")).toBeInTheDocument();
    expect(screen.queryByLabelText("類別")).toBeNull();
  });

  it("keeps all the ordinary filters too", () => {
    renderBar({ filters: DEFAULT_CURATE_FILTERS, curate: true });
    for (const name of ["相關度：高", "主題", "來源網域", "主要讀者", "日期依據", "摘要", "也顯示排除、近似重複、內容不足"]) {
      expect(screen.getByLabelText(name)).toBeInTheDocument();
    }
  });
});
