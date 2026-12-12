import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { LanguageProvider } from "../lib/i18n";
import { en } from "../lib/i18n/en";
import { zh } from "../lib/i18n/zh";
import { ToastProvider } from "../lib/toasts";
import type { Curation } from "../lib/types";
import { installFetch, json, type FakeCall } from "../test/fakeFetch";
import { ACCESS_LABEL_EN, field, frCuration, typed } from "../test/fullReportSamples";
import { firstCjkLine, uiText } from "../test/i18nKit";
import { CurationControls } from "./CurationControls";

/**
 * full_report.feature, the controls of one report: change the type (FR-11), back to automatic (FR-12), change the
 * access (FR-14), no access select unless the type is Full Report (FR-15), the stored access comes back (FR-16),
 * a failed save (FR-17), English (FR-19).
 * Selects: 類型 / Type (options: auto, full_report, news, short_article) and 取得方式 / Access (auto, free,
 * form_required, paid, failed, unknown). Body of the PUT: {content_type} or {report_access}; null = automatic.
 */

beforeEach(() => {
  vi.spyOn(console, "warn").mockImplementation(() => {});
  vi.spyOn(console, "error").mockImplementation(() => {});
});
afterEach(() => vi.unstubAllGlobals());

const MANUAL = zh["curate.manual"];

function renderControls(initial: Curation) {
  return render(
    <LanguageProvider>
      <ToastProvider>
        <CurationControls reportId={1} curation={initial} reportStatus="summarized" />
      </ToastProvider>
    </LanguageProvider>,
  );
}

const result = (c: Curation) => json(200, { curation: c, changed: true, warnings: [] });
const toastTexts = () => screen.queryAllByTestId("toast").map((el) => el.textContent);
const typeSelect = () => screen.getByRole("combobox", { name: "類型" }) as HTMLSelectElement;
const accessSelect = () => screen.getByRole("combobox", { name: "取得方式" }) as HTMLSelectElement;
const putBodies = (calls: FakeCall[]) => calls.filter((c) => c.method === "PUT").map((c) => JSON.parse(String(c.init.body)));
const optionsOf = (select: HTMLSelectElement) => Array.from(select.options).map((o) => [o.value, o.textContent]);

describe("CurationControls: type", () => {
  it("FR-11 the type select lists 自動（News） and the three types", () => {
    renderControls(typed(1, "news"));
    expect(optionsOf(typeSelect())).toEqual([
      ["auto", "自動（News）"],
      ["full_report", "Full Report"],
      ["news", "News"],
      ["short_article", "Short Article"],
    ]);
    expect(typeSelect()).toHaveValue("auto");
  });

  it("FR-11 a report that was never judged says 自動（未判斷）, not 自動（無）, which the library and subfolder selects already use", () => {
    renderControls(typed(1, null));
    expect(optionsOf(typeSelect())[0]).toEqual(["auto", "自動（未判斷）"]);
  });

  it("FR-11 changing News to Full Report sends {content_type}, shows the manual mark, the tick and one toast", async () => {
    const calls = installFetch({
      "PUT /api/reports/1/classification": () =>
        result(frCuration(1, { content_type: field("full_report", "news", "full_report"), report_access: field("unknown", null, null) })),
    });
    renderControls(typed(1, "news"));
    expect(screen.queryByTestId("saved-tick")).toBeNull();
    await userEvent.selectOptions(typeSelect(), "full_report");
    await waitFor(() => expect(typeSelect()).toHaveValue("full_report"));
    expect(putBodies(calls)).toEqual([{ content_type: "full_report" }]);
    expect(new Headers(calls.find((c) => c.method === "PUT")!.init.headers).get("X-MIR-Request")).toBe("1");
    // 「手動」 in the feature is the existing manual mark of the controls
    expect(within(typeSelect().parentElement as HTMLElement).getByText(MANUAL)).toBeInTheDocument();
    expect(screen.getByTestId("saved-tick")).toBeInTheDocument();
    await waitFor(() => expect(toastTexts()).toHaveLength(1));
    expect(toastTexts()[0]).toBeTruthy();
  });

  it("FR-11 the type chosen shows only after the server answered, and the select cannot be used meanwhile", async () => {
    let release: (r: Response) => void = () => {};
    installFetch({ "PUT /api/reports/1/classification": () => new Promise<Response>((resolve) => (release = resolve)) });
    renderControls(typed(1, "news"));
    await userEvent.selectOptions(typeSelect(), "short_article");
    expect(typeSelect()).toHaveValue("auto");
    expect(typeSelect()).toHaveAttribute("aria-disabled", "true");
    release(result(frCuration(1, { content_type: field("short_article", "news", "short_article") })));
    await waitFor(() => expect(typeSelect()).toHaveValue("short_article"));
  });

  it("FR-12 choosing 自動（News） again sends null and the manual mark goes away", async () => {
    const calls = installFetch({
      "PUT /api/reports/1/classification": () => result(frCuration(1, { content_type: field("news", "news", null) })),
    });
    renderControls(frCuration(1, { content_type: field("full_report", "news", "full_report"), report_access: field("unknown", null, null) }));
    expect(typeSelect()).toHaveValue("full_report");
    expect(within(typeSelect().parentElement as HTMLElement).getByText(MANUAL)).toBeInTheDocument();
    await userEvent.selectOptions(typeSelect(), "自動（News）");
    await waitFor(() => expect(typeSelect()).toHaveValue("auto"));
    expect(putBodies(calls)).toEqual([{ content_type: null }]);
    expect(within(typeSelect().parentElement as HTMLElement).queryByText(MANUAL)).toBeNull();
    // not a Full Report any more: no access select
    expect(screen.queryByRole("combobox", { name: "取得方式" })).toBeNull();
  });
});

describe("CurationControls: access", () => {
  it("FR-14 a Full Report has an access select: 自動（未確認） and the five values in order", () => {
    renderControls(typed(1, "full_report"));
    expect(optionsOf(accessSelect())).toEqual([
      ["auto", "自動（未確認）"],
      ["free", "免費下載"],
      ["form_required", "需提供個人資料"],
      ["paid", "需付費"],
      ["failed", "取得失敗"],
      ["unknown", "未確認"],
    ]);
    expect(accessSelect()).toHaveValue("auto");
  });

  it("FR-14 changing the access sends {report_access} and shows the manual mark next to it only", async () => {
    const calls = installFetch({
      "PUT /api/reports/1/classification": () =>
        result(frCuration(1, { content_type: field("full_report"), report_access: field("form_required", null, "form_required") })),
    });
    renderControls(typed(1, "full_report"));
    await userEvent.selectOptions(accessSelect(), "form_required");
    await waitFor(() => expect(accessSelect()).toHaveValue("form_required"));
    expect(putBodies(calls)).toEqual([{ report_access: "form_required" }]);
    expect(within(accessSelect().parentElement as HTMLElement).getByText(MANUAL)).toBeInTheDocument();
    expect(within(typeSelect().parentElement as HTMLElement).queryByText(MANUAL)).toBeNull();
    expect(screen.getByTestId("saved-tick")).toBeInTheDocument();
    await waitFor(() => expect(toastTexts()).toHaveLength(1));
  });

  it("FR-14 choosing 自動 again sends null for the access", async () => {
    const calls = installFetch({
      "PUT /api/reports/1/classification": () => result(typed(1, "full_report")),
    });
    renderControls(typed(1, "full_report", field("paid", null, "paid")));
    expect(accessSelect()).toHaveValue("paid");
    await userEvent.selectOptions(accessSelect(), "自動（未確認）");
    await waitFor(() => expect(accessSelect()).toHaveValue("auto"));
    expect(putBodies(calls)).toEqual([{ report_access: null }]);
  });

  it.each(["news", "short_article", null] as const)("FR-15 a report whose type is %s has no access select", (kind) => {
    renderControls(typed(1, kind));
    expect(screen.queryByRole("combobox", { name: "取得方式" })).toBeNull();
    expect(screen.queryByText("取得方式")).toBeNull();
    expect(screen.getByRole("combobox", { name: "類型" })).toBeInTheDocument();
  });

  it("FR-15 the access select follows the type: it appears after the type becomes Full Report", async () => {
    installFetch({
      "PUT /api/reports/1/classification": () =>
        result(frCuration(1, { content_type: field("full_report", "news", "full_report"), report_access: field("unknown", null, null) })),
    });
    renderControls(typed(1, "news"));
    expect(screen.queryByRole("combobox", { name: "取得方式" })).toBeNull();
    await userEvent.selectOptions(typeSelect(), "full_report");
    expect(await screen.findByRole("combobox", { name: "取得方式" })).toHaveValue("auto");
  });

  it("FR-16 a Full Report with access 需付費 changed to News hides the access, and back brings 需付費 again", async () => {
    let step = 0;
    const calls = installFetch({
      "PUT /api/reports/1/classification": () => {
        step += 1;
        return result(
          step === 1
            ? frCuration(1, { content_type: field("news", "full_report", "news"), report_access: field(null, null, "paid") })
            : frCuration(1, { content_type: field("full_report", "full_report", "full_report"), report_access: field("paid", null, "paid") }),
        );
      },
    });
    renderControls(frCuration(1, { content_type: field("full_report"), report_access: field("paid", null, "paid") }));
    expect(accessSelect()).toHaveValue("paid");
    await userEvent.selectOptions(typeSelect(), "news");
    await waitFor(() => expect(screen.queryByRole("combobox", { name: "取得方式" })).toBeNull());
    await userEvent.selectOptions(typeSelect(), "full_report");
    expect(await screen.findByRole("combobox", { name: "取得方式" })).toHaveValue("paid");
    expect(within(accessSelect().parentElement as HTMLElement).getByText(MANUAL)).toBeInTheDocument();
    expect(putBodies(calls)).toEqual([{ content_type: "news" }, { content_type: "full_report" }]); // the access is never re-sent
  });
});

describe("CurationControls: a save that fails", () => {
  it.each([
    [409, { detail: "後端說：不行" }],
    [503, { detail: "busy" }],
  ])("FR-17 a %s answer on a type change shows the error, puts the select back, and gives no tick and no toast", async (status, body) => {
    installFetch({ "PUT /api/reports/1/classification": () => json(status, body) });
    renderControls(typed(1, "news"));
    await userEvent.selectOptions(typeSelect(), "full_report");
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveClass("text-danger");
    expect(alert.textContent).toBeTruthy();
    expect(typeSelect()).toHaveValue("auto");
    expect(screen.queryByTestId("saved-tick")).toBeNull();
    expect(toastTexts()).toEqual([]);
    expect(console.error).toHaveBeenCalled();
  });

  it("FR-17 a refused access change (422 with a reason) shows the reason and keeps the old value", async () => {
    installFetch({
      "PUT /api/reports/1/classification": () =>
        json(422, { detail: "只有 Full Report 可以設定取得方式", code: "curate.access_needs_full_report" }),
    });
    renderControls(typed(1, "full_report"));
    await userEvent.selectOptions(accessSelect(), "paid");
    expect(await screen.findByRole("alert")).toHaveTextContent("只有 Full Report 可以設定取得方式");
    expect(accessSelect()).toHaveValue("auto");
    expect(screen.queryByTestId("saved-tick")).toBeNull();
    expect(toastTexts()).toEqual([]);
  });

  it("FR-17 a network error on a type change is shown, the select goes back, no toast", async () => {
    installFetch({});
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new TypeError("down")));
    renderControls(typed(1, "news"));
    await userEvent.selectOptions(typeSelect(), "short_article");
    expect(await screen.findByRole("alert")).toBeInTheDocument();
    expect(typeSelect()).toHaveValue("auto");
    expect(toastTexts()).toEqual([]);
  });
});

describe("CurationControls: English", () => {
  it("FR-19 the selects, their options and the manual mark are in English", async () => {
    localStorage.setItem("mir.lang", "en");
    installFetch({
      "PUT /api/reports/1/classification": () =>
        result(frCuration(1, { content_type: field("full_report", "news", "full_report"), report_access: field("unknown", null, null) })),
    });
    const { container } = renderControls(typed(1, "news"));
    const type = screen.getByRole("combobox", { name: "Type" }) as HTMLSelectElement;
    expect(optionsOf(type)).toEqual([
      ["auto", "Auto (News)"],
      ["full_report", "Full Report"],
      ["news", "News"],
      ["short_article", "Short Article"],
    ]);
    await userEvent.selectOptions(type, "full_report");
    const access = (await screen.findByRole("combobox", { name: "Access" })) as HTMLSelectElement;
    expect(optionsOf(access)).toEqual([
      ["auto", "Auto (Not checked)"],
      ["free", ACCESS_LABEL_EN.free],
      ["form_required", ACCESS_LABEL_EN.form_required],
      ["paid", ACCESS_LABEL_EN.paid],
      ["failed", ACCESS_LABEL_EN.failed],
      ["unknown", ACCESS_LABEL_EN.unknown],
    ]);
    expect(within(type.parentElement as HTMLElement).getByText(en["curate.manual"])).toBeInTheDocument();
    expect(firstCjkLine(uiText(container))).toBeNull();
  });
});
