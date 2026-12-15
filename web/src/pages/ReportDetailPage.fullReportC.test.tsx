import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ME, installFetch, json, type FakeCall, type FakeHandler } from "../test/fakeFetch";
import { SAVED_PDF } from "../test/fullReportBSamples";
import {
  FORM_FIELDS,
  FORM_PAGE_URL,
  TEXT_EN,
  TEXT_ZH,
  UPLOADED,
  fgCuration,
  fgDetail,
  fieldsEn,
  fieldsZh,
} from "../test/fullReportCSamples";
import { CJK } from "../test/i18nContract";
import { renderApp } from "../test/renderApp";
import { OPTIONS, curationItem, curationPage } from "../test/samples";
import { CHIP } from "../lib/ui";

/**
 * full_report.feature part C, the report detail page of a report that asks for personal data.
 *   personal-data       the block between the metadata list and the curation panel, only for an effective Full Report
 *                       whose effective access is 需提供個人資料: the notice, form-page-link (申請頁) and form-fields
 *   report-pdf-upload   the upload block (heading, report-pdf-file, report-pdf-submit) of every effective Full Report
 *                       that is not an internal upload. The upload itself is in ReportPdfUpload.fullReportC.test.tsx
 *   registration-chip   註冊取得, whenever `registration_obtained`
 *   skip-download-toggle  the 不下載 button in the curation panel
 */

const TITLE = "Market Report";
const ID = 7;

beforeEach(() => {
  vi.spyOn(console, "warn").mockImplementation(() => {});
  vi.spyOn(console, "error").mockImplementation(() => {});
});
afterEach(() => vi.unstubAllGlobals());

async function open(change: Record<string, unknown> = {}, lang: "zh-Hant" | "en" = "zh-Hant", extra: Record<string, FakeHandler> = {}): Promise<FakeCall[]> {
  localStorage.setItem("mir.lang", lang);
  const report = fgDetail(ID, { title: TITLE, ...change }) as unknown as Record<string, unknown>;
  const state = fgCuration(ID, Boolean(report.skip_download), report.report_access as string | null, report.content_type as string | null);
  const calls = installFetch({
    "GET /api/auth/me": () => json(200, ME),
    "GET /api/reports/filters": () => json(200, OPTIONS),
    "GET /api/curation/reports": () => json(200, curationPage([curationItem(ID)])),
    [`GET /api/reports/${ID}/curation`]: () => json(200, { curation: state, history: [] }),
    [`GET /api/reports/${ID}`]: () => json(200, report),
    ...extra,
  });
  renderApp(`/reports/${ID}`);
  await screen.findByRole("heading", { name: TITLE });
  return calls;
}

const classes = (group: string) => group.split(" ");
const block = () => screen.getByTestId("personal-data");
const uploadBlock = () => screen.getByTestId("report-pdf-upload");
const follows = (a: Node, b: Node) => Boolean(a.compareDocumentPosition(b) & Node.DOCUMENT_POSITION_FOLLOWING);
const NOT_A_FULL_REPORT = { report_access: null, summary_source: null, download_pending: false };

describe("report detail page: a report that asks for personal data", () => {
  it("FG-03 shows the notice, the application page link and the fields the page asks for", async () => {
    await open();
    expect(block()).toHaveTextContent(TEXT_ZH.notice);
    const link = within(block()).getByTestId("form-page-link");
    expect(link.tagName).toBe("A");
    expect(link).toHaveTextContent(new RegExp(`^${TEXT_ZH.formPage}$`));
    expect(link.getAttribute("href")).toBe(FORM_PAGE_URL);
    expect(link).toHaveAttribute("target", "_blank");
    expect(link.getAttribute("rel") ?? "").toContain("noopener");
    const fields = within(block()).getByTestId("form-fields");
    expect(fields.textContent?.trim()).toBe(fieldsZh(FORM_FIELDS));
    expect(fields.textContent?.trim()).toBe("要求填寫：First Name、Email、Company");
  });

  it("FG-03 the report's name and publisher are on the page, and the access says 需提供個人資料", async () => {
    await open({ publisher: "Example Research" });
    expect(block()).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: TITLE })).toBeInTheDocument();
    expect(screen.getByText("Example Research")).toBeInTheDocument();
    expect(screen.getByTestId("detail-report-access")).toHaveTextContent("需提供個人資料");
    expect(screen.getByTestId("detail-summary-source")).toHaveTextContent(/^僅網頁介紹$/);
  });

  it("FG-03 the block sits between the metadata list and the curation panel", async () => {
    await open();
    const list = document.querySelector("dl");
    expect(list).not.toBeNull();
    expect(follows(list as Element, block())).toBe(true);
    expect(follows(block(), screen.getByTestId("curation-panel"))).toBe(true);
  });

  it("FG-03 the fields are the ones the server sends, joined with 、", async () => {
    await open({ form_fields: ["姓名", "公司 Email"] });
    expect(screen.getByTestId("form-fields").textContent?.trim()).toBe("要求填寫：姓名、公司 Email");
  });

  it("FG-03 one field has no separator", async () => {
    await open({ form_fields: ["Work Email"] });
    expect(screen.getByTestId("form-fields").textContent?.trim()).toBe("要求填寫：Work Email");
  });

  it("FG-04 when no field was recognized it says so, and the application page link is still there", async () => {
    await open({ form_fields: [] });
    const fields = within(block()).getByTestId("form-fields");
    expect(fields.textContent?.trim()).toBe(TEXT_ZH.fieldsNone);
    expect(fields.textContent).not.toContain("要求填寫：");
    expect(within(block()).getByTestId("form-page-link").getAttribute("href")).toBe(FORM_PAGE_URL);
    expect(block()).toHaveTextContent(TEXT_ZH.notice);
  });

  it("FG-03 without an application page there is no link, the rest of the block stays", async () => {
    await open({ form_page_url: null });
    expect(within(block()).queryByTestId("form-page-link")).toBeNull();
    expect(block()).toHaveTextContent(TEXT_ZH.notice);
    expect(within(block()).getByTestId("form-fields")).toBeInTheDocument();
  });

  it.each(["javascript:alert(1)", "data:text/html,<script>alert(1)</script>", "ftp://example.com/form", "not a url", "//example.com/form"])(
    "FG-03 an application page address that is not http(s) (%s) never becomes a link",
    async (url) => {
      await open({ form_page_url: url });
      expect(within(block()).queryByTestId("form-page-link")).toBeNull();
      expect(block().querySelectorAll("a")).toHaveLength(0);
      for (const a of Array.from(document.querySelectorAll("a"))) expect(a.getAttribute("href") ?? "").not.toMatch(/^(javascript|data|ftp):/i);
    },
  );

  it.each(["free", "paid", "failed", "unknown"])("FG-03 a Full Report whose access is %s has no such block", async (access) => {
    await open({ report_access: access, download_pending: false });
    expect(screen.queryByTestId("personal-data")).toBeNull();
    expect(screen.queryByTestId("form-page-link")).toBeNull();
    expect(screen.queryByTestId("form-fields")).toBeNull();
    expect(document.body.textContent).not.toContain("系統不會代填或送出表單");
  });

  it.each(["news", "short_article", null] as const)("FG-03 a report whose type is %s has no such block, whatever was stored about a form", async (kind) => {
    await open({ content_type: kind, ...NOT_A_FULL_REPORT });
    expect(screen.queryByTestId("personal-data")).toBeNull();
    expect(screen.queryByTestId("form-page-link")).toBeNull();
  });
});

describe("report detail page: the upload block", () => {
  it("FG-10 a waiting report has the block: heading, a PDF file input, and 上傳 disabled until a file is chosen", async () => {
    await open();
    expect(within(uploadBlock()).getByRole("heading", { name: TEXT_ZH.uploadTitle })).toBeInTheDocument();
    const input = within(uploadBlock()).getByTestId("report-pdf-file") as HTMLInputElement;
    expect(input.tagName).toBe("INPUT");
    expect(input.type).toBe("file");
    expect(input.getAttribute("accept")).toBe(".pdf,application/pdf");
    expect(input.multiple).toBe(false);
    const submit = within(uploadBlock()).getByTestId("report-pdf-submit");
    expect(submit.tagName).toBe("BUTTON");
    expect(submit).toHaveTextContent(new RegExp(`^${TEXT_ZH.uploadSubmit}$`));
    expect(submit).toBeDisabled();
    expect(screen.queryByTestId("report-pdf-processing")).toBeNull();
    expect(screen.queryByTestId("report-pdf-upload-error")).toBeNull();
    expect(screen.queryByTestId("registration-chip")).toBeNull();
  });

  it("FG-10 opening the page sends nothing", async () => {
    const calls = await open();
    expect(calls.filter((c) => c.method !== "GET")).toEqual([]);
  });

  it("FG-13 a Full Report whose free download failed has the upload block too (and no personal-data block)", async () => {
    await open({ report_access: "failed", download_pending: false, report_error: "HTTP 404" });
    expect(within(uploadBlock()).getByTestId("report-pdf-file")).toBeInTheDocument();
    expect(within(uploadBlock()).getByTestId("report-pdf-submit")).toBeInTheDocument();
    expect(screen.queryByTestId("personal-data")).toBeNull();
  });

  it.each(["free", "paid", "unknown"])("FG-13 every Full Report has the upload block, also one whose access is %s", async (access) => {
    await open({ report_access: access, download_pending: false });
    expect(within(uploadBlock()).getByTestId("report-pdf-submit")).toBeInTheDocument();
  });

  it("FG-14 a Full Report that already has a PDF keeps the upload block, next to the saved PDF", async () => {
    await open({ ...SAVED_PDF, download_pending: false });
    expect(screen.getByTestId("report-pdf")).toBeInTheDocument();
    expect(within(uploadBlock()).getByTestId("report-pdf-file")).toBeInTheDocument();
    expect(within(uploadBlock()).getByTestId("report-pdf-submit")).toBeDisabled();
  });

  it.each(["news", "short_article", null] as const)("FG-20 a report whose type is %s has no upload block", async (kind) => {
    await open({ content_type: kind, ...NOT_A_FULL_REPORT });
    expect(screen.queryByTestId("report-pdf-upload")).toBeNull();
    expect(screen.queryByTestId("report-pdf-file")).toBeNull();
    expect(screen.queryByTestId("report-pdf-submit")).toBeNull();
    expect(document.body.textContent).not.toContain(TEXT_ZH.uploadTitle);
  });

  it("FG-20 an internal (purchased) upload has no upload block, even when its type is Full Report", async () => {
    await open({
      source_type: "upload",
      license_scope: "internal only",
      sharepoint_url: null,
      library: "Internal Insight",
      report_access: "unknown",
      download_pending: false,
    });
    expect(screen.getByTestId("detail-content-type")).toHaveTextContent("Full Report");
    expect(screen.queryByTestId("report-pdf-upload")).toBeNull();
    expect(screen.queryByTestId("report-pdf-file")).toBeNull();
  });
});

describe("report detail page: after the client's PDF was read", () => {
  it("FG-11 the report is marked 註冊取得 in the plain chip and is still a public-source report", async () => {
    await open(UPLOADED);
    const chip = screen.getByTestId("registration-chip");
    expect(chip).toHaveTextContent(new RegExp(`^${TEXT_ZH.registration}$`));
    expect(chip).toHaveClass(...classes(CHIP));
    expect(chip.className).not.toContain("warn");
    // not an internal purchase: no 來源類型 row, no 內部購買 label, the original link is the public address
    expect(screen.queryByText("來源類型")).toBeNull();
    expect(document.body.textContent).not.toContain("內部購買");
    const url = `https://example.com/${ID}`;
    expect(screen.getByRole("link", { name: url })).toHaveAttribute("href", url);
    expect(screen.getByTestId("detail-report-access")).toHaveTextContent("需提供個人資料");
  });

  it.each([
    ["a PDF the system downloaded", { ...SAVED_PDF, download_pending: false, registration_obtained: false }],
    ["a waiting report", {}],
    ["a server that does not send the field", { ...SAVED_PDF, download_pending: false, registration_obtained: undefined }],
  ])("FG-11 %s is not marked 註冊取得", async (_name, change) => {
    await open(change);
    expect(screen.queryByTestId("registration-chip")).toBeNull();
    expect(document.body.textContent).not.toContain(TEXT_ZH.registration);
  });

  it("FG-12 the uploaded PDF can be opened and downloaded, and the summary says 全文", async () => {
    await open(UPLOADED);
    const pdf = screen.getByTestId("report-pdf");
    expect(within(pdf).getByTestId("pdf-open")).toHaveTextContent(/^新分頁開啟$/);
    expect(within(pdf).getByTestId("pdf-open").getAttribute("href")).toBe(`/api/reports/${ID}/pdf`);
    expect(within(pdf).getByTestId("pdf-download")).toHaveTextContent(/^下載$/);
    expect(within(pdf).getByTestId("pdf-download").getAttribute("href")).toBe(`/api/reports/${ID}/pdf?download=1`);
    expect(pdf).toHaveTextContent("12 頁");
    expect(screen.getByTestId("detail-summary-source")).toHaveTextContent(/^全文$/);
    expect(screen.queryByTestId("report-pdf-processing")).toBeNull();
    expect(screen.queryByTestId("report-pdf-upload-error")).toBeNull();
  });
});

describe("report detail page: 不下載 in the curation panel", () => {
  const panel = () => within(screen.getByTestId("curation-panel"));
  const PUT = `PUT /api/reports/${ID}/classification`;
  const putBodies = (calls: FakeCall[]) => calls.filter((c) => c.method === "PUT").map((c) => JSON.parse(String(c.init.body)));

  it("FG-09 a waiting report has the button; a click saves it and shows the pressed button, the tick and one toast", async () => {
    const calls = await open({}, "zh-Hant", {
      [PUT]: () => json(200, { curation: fgCuration(ID, true), changed: true, warnings: [] }),
    });
    const toggle = await panel().findByTestId("skip-download-toggle");
    expect(toggle).toHaveTextContent(new RegExp(`^${TEXT_ZH.skipToggle}$`));
    expect(toggle).toHaveAttribute("aria-pressed", "false");
    await userEvent.click(toggle);
    await waitFor(() => expect(panel().getByTestId("skip-download-toggle")).toHaveAttribute("aria-pressed", "true"));
    expect(putBodies(calls)).toEqual([{ skip_download: true }]);
    expect(panel().getByTestId("saved-tick")).toBeInTheDocument();
    await waitFor(() => expect(screen.getAllByTestId("toast")).toHaveLength(1));
  });

  it("FG-09 a report already marked 不下載 shows the button pressed and a click takes it back", async () => {
    const calls = await open({ skip_download: true, download_pending: false }, "zh-Hant", {
      [PUT]: () => json(200, { curation: fgCuration(ID, false), changed: true, warnings: [] }),
    });
    const toggle = await panel().findByTestId("skip-download-toggle");
    expect(toggle).toHaveAttribute("aria-pressed", "true");
    await userEvent.click(toggle);
    await waitFor(() => expect(panel().getByTestId("skip-download-toggle")).toHaveAttribute("aria-pressed", "false"));
    expect(putBodies(calls)).toEqual([{ skip_download: false }]);
  });

  it("FG-09 a refused save shows the reason in the panel, leaves the button as it was and gives no toast", async () => {
    await open({}, "zh-Hant", { [PUT]: () => json(409, { detail: "後端說：不行" }) });
    await userEvent.click(await panel().findByTestId("skip-download-toggle"));
    expect(await panel().findByRole("alert")).toHaveTextContent("後端說：不行");
    expect(panel().getByTestId("skip-download-toggle")).toHaveAttribute("aria-pressed", "false");
    expect(panel().queryByTestId("saved-tick")).toBeNull();
    expect(screen.queryAllByTestId("toast")).toEqual([]);
  });

  it("FG-09 once the PDF is there the button is gone", async () => {
    await open(UPLOADED);
    await panel().findByRole("combobox", { name: "取得方式" });
    expect(panel().queryByTestId("skip-download-toggle")).toBeNull();
  });

  it.each(["free", "unknown"])("FG-09 a Full Report whose access is %s has no button", async (access) => {
    await open({ report_access: access, download_pending: false });
    await panel().findByRole("combobox", { name: "取得方式" });
    expect(panel().queryByTestId("skip-download-toggle")).toBeNull();
  });
});

describe("report detail page: English (part C)", () => {
  it("FG-25 the personal-data block is in English", async () => {
    await open({}, "en");
    expect(block()).toHaveTextContent(TEXT_EN.notice);
    expect(within(block()).getByTestId("form-page-link")).toHaveTextContent(new RegExp(`^${TEXT_EN.formPage}$`));
    expect(within(block()).getByTestId("form-fields").textContent?.trim()).toBe(fieldsEn(FORM_FIELDS));
    expect(within(block()).getByTestId("form-fields").textContent?.trim()).toBe("Asks for: First Name, Email, Company");
    expect(block().textContent).not.toMatch(CJK);
  });

  it("FG-25 no recognized field says Could not recognize the requested fields", async () => {
    await open({ form_fields: [] }, "en");
    expect(within(block()).getByTestId("form-fields").textContent?.trim()).toBe(TEXT_EN.fieldsNone);
    expect(block().textContent).not.toMatch(CJK);
  });

  it("FG-25 the upload block says Upload the full report PDF and Upload", async () => {
    await open({}, "en");
    expect(within(uploadBlock()).getByRole("heading", { name: TEXT_EN.uploadTitle })).toBeInTheDocument();
    expect(within(uploadBlock()).getByTestId("report-pdf-submit")).toHaveTextContent(new RegExp(`^${TEXT_EN.uploadSubmit}$`));
    expect(uploadBlock().textContent).not.toMatch(CJK);
    for (const el of Array.from(uploadBlock().querySelectorAll("[aria-label],[title]"))) {
      expect(`${el.getAttribute("aria-label") ?? ""}${el.getAttribute("title") ?? ""}`).not.toMatch(CJK);
    }
  });

  it("FG-25 the mark of an uploaded PDF says Obtained by registration", async () => {
    await open(UPLOADED, "en");
    expect(screen.getByTestId("registration-chip")).toHaveTextContent(new RegExp(`^${TEXT_EN.registration}$`));
  });

  it("FG-25 the button in the curation panel says Skip download", async () => {
    await open({}, "en");
    const toggle = await within(screen.getByTestId("curation-panel")).findByTestId("skip-download-toggle");
    expect(toggle).toHaveTextContent(new RegExp(`^${TEXT_EN.skipToggle}$`));
  });
});
