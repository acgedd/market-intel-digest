import { act, fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { en } from "../lib/i18n/en";
import { zh } from "../lib/i18n/zh";
import { UPLOAD_TIMEOUT_MS } from "../lib/uploadLimit";
import { ALERT_DANGER } from "../lib/ui";
import { ME, installFetch, json, type FakeCall, type FakeHandler } from "../test/fakeFetch";
import {
  NEW_SUMMARY,
  OLD_SUMMARY,
  TEXT_EN,
  TEXT_ZH,
  UPLOADED,
  duplicateEn,
  duplicateZh,
  fgCuration,
  fgDetail,
  pdfFile,
  sizedFile,
} from "../test/fullReportCSamples";
import { CJK } from "../test/i18nContract";
import { renderApp } from "../test/renderApp";
import { OPTIONS, curationItem, curationPage } from "../test/samples";
import { MAX_UPLOAD_BYTES } from "./UploadPage";

/**
 * full_report.feature part C: uploading the PDF the client downloaded by hand, on the report's own detail page.
 * Elements (all inside data-testid="report-pdf-upload" unless said otherwise):
 *   report-pdf-file          the file input
 *   report-pdf-submit        上傳 / Upload: disabled until a file is chosen and while sending
 *   report-pdf-processing    處理中… / Processing…: after the 202 answer, or while `report_upload_status` is
 *                            "processing"; the detail is then read again every 5 seconds until the status changes,
 *                            without the page going back to its loading state; the reading stops when the page is left
 *   report-pdf-upload-error  the danger alert: the reason of a failed processing (`report_upload_error`), the server's
 *                            reason of a refused upload, or the reason of the check the browser makes before sending
 * When the status becomes "done" the page shows the new summary, 全文, the saved PDF block, 註冊取得, a tick in the
 * upload block and one success toast (data-kind="report_pdf_uploaded"). A failure never makes a toast.
 */

const TITLE = "Market Report";
const ID = 7;
const DETAIL = `/api/reports/${ID}`;
const POST = `POST /api/reports/${ID}/report-pdf`;
const FAKE_TIMERS: Parameters<typeof vi.useFakeTimers>[0] = { toFake: ["setTimeout", "clearTimeout", "setInterval", "clearInterval"] };
const FAILED_REASON = "AI 摘要失敗：回答被截斷";

let errorSpy: ReturnType<typeof vi.spyOn>;
beforeEach(() => {
  vi.spyOn(console, "warn").mockImplementation(() => {});
  errorSpy = vi.spyOn(console, "error").mockImplementation(() => {});
});
afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

interface Server {
  calls: FakeCall[];
  /** What GET /api/reports/7 answers; a test changes it to play the server's part. */
  report: Record<string, unknown>;
}

/** The 202 answer; like the real route it saves the PDF and sets the status at once (the summary is not touched yet). */
function accepts(server: Server): FakeHandler {
  return () => {
    server.report = { ...server.report, report_upload_status: "processing", download_pending: false, has_pdf: true, pdf_source: "upload", pdf_pages: 12 };
    return json(202, { id: ID, report_upload_status: "processing" });
  };
}

function install(start: Record<string, unknown> = {}, post?: (server: Server) => FakeHandler, lang: "zh-Hant" | "en" = "zh-Hant"): Server {
  localStorage.setItem("mir.lang", lang);
  const server: Server = { calls: [], report: fgDetail(ID, { title: TITLE, ...start }) as unknown as Record<string, unknown> };
  server.calls = installFetch({
    "GET /api/auth/me": () => json(200, ME),
    "GET /api/reports/filters": () => json(200, OPTIONS),
    "GET /api/curation/reports": () => json(200, curationPage([curationItem(ID)])),
    [`GET ${DETAIL}/curation`]: () => json(200, { curation: fgCuration(ID), history: [] }),
    [`GET ${DETAIL}`]: () => json(200, server.report),
    [POST]: (url, init) => (post ?? accepts)(server)(url, init),
  });
  return server;
}

/** Real timers: open the page and wait for the report. */
async function open(start: Record<string, unknown> = {}, post?: (server: Server) => FakeHandler, lang: "zh-Hant" | "en" = "zh-Hant") {
  const server = install(start, post, lang);
  const view = renderApp(`/reports/${ID}`);
  await screen.findByRole("heading", { name: TITLE });
  return { server, view };
}

const tick = (ms: number) =>
  act(async () => {
    await vi.advanceTimersByTimeAsync(ms);
  });
/** Fake timers: let the pending requests and state changes run without moving the clock. */
async function settle() {
  for (let i = 0; i < 10; i++) await tick(0);
}

const uploadBlock = () => screen.getByTestId("report-pdf-upload");
const fileInput = () => screen.getByTestId("report-pdf-file") as HTMLInputElement;
const submit = () => screen.getByTestId("report-pdf-submit") as HTMLButtonElement;
const processing = () => screen.queryByTestId("report-pdf-processing");
const uploadError = () => screen.queryByTestId("report-pdf-upload-error");
const toasts = () => screen.queryAllByTestId("toast");
const classes = (group: string) => group.split(" ");
const detailGets = (calls: FakeCall[]) => calls.filter((c) => c.method === "GET" && c.url.pathname === DETAIL).length;
const posts = (calls: FakeCall[]) => calls.filter((c) => c.method === "POST");
const chosenName = () => fileInput().files?.[0]?.name ?? null;

/** Choose a file. `applyAccept: false` lets a test choose a file the input's `accept` would hide in a real file dialog. */
async function choose(file: File) {
  await userEvent.setup({ applyAccept: false }).upload(fileInput(), file);
}

/** Choose a good PDF with real timers, switch to fake timers and press 上傳. */
async function chooseAndSend(file: File = pdfFile()) {
  await choose(file);
  expect(submit()).toBeEnabled();
  vi.useFakeTimers(FAKE_TIMERS);
  fireEvent.click(submit());
  await settle();
}

/** Real timers: choose a file and press 上傳 when the page lets it be pressed. */
async function chooseAndTry(file: File) {
  await choose(file);
  if (!submit().disabled) await userEvent.click(submit());
}

describe("uploading the PDF: sending", () => {
  it("FG-10 上傳 is disabled until a file is chosen", async () => {
    const { server } = await open();
    expect(submit()).toBeDisabled();
    await userEvent.click(submit());
    expect(posts(server.calls)).toHaveLength(0);
    await choose(pdfFile());
    expect(submit()).toBeEnabled();
    expect(chosenName()).toBe("report.pdf");
    expect(posts(server.calls)).toHaveLength(0); // choosing a file sends nothing
    expect(uploadError()).toBeNull();
  });

  it("FG-10 上傳 sends the chosen file to this report as multipart with the cross-site header", async () => {
    const { server } = await open();
    await choose(pdfFile("my-download.pdf"));
    await userEvent.click(submit());
    await waitFor(() => expect(posts(server.calls)).toHaveLength(1));
    const post = posts(server.calls)[0];
    expect(post.url.pathname).toBe(`${DETAIL}/report-pdf`);
    const headers = new Headers(post.init.headers);
    expect(headers.get("X-MIR-Request")).toBe("1");
    expect(headers.get("Content-Type")).toBeNull();
    expect(post.init.body).toBeInstanceOf(FormData);
    const form = post.init.body as FormData;
    expect([...form.keys()]).toEqual(["file"]);
    expect((form.get("file") as File).name).toBe("my-download.pdf");
  });

  it("FG-10 while the file is being sent 上傳 is disabled, so it cannot be sent twice", async () => {
    let release: () => void = () => {};
    const { server } = await open({}, (s) => (url, init) =>
      new Promise<Response>((resolve) => {
        release = () => resolve(accepts(s)(url, init));
      }),
    );
    await choose(pdfFile());
    await userEvent.click(submit());
    await waitFor(() => expect(posts(server.calls)).toHaveLength(1));
    expect(submit()).toBeDisabled();
    fireEvent.click(submit());
    expect(posts(server.calls)).toHaveLength(1);
    expect(processing()).toBeNull(); // not accepted yet
    release();
    await waitFor(() => expect(processing()).not.toBeNull());
    expect(posts(server.calls)).toHaveLength(1);
  });
});

describe("uploading the PDF: processing", () => {
  it("FG-10 after the 202 answer the page says 處理中…, reads the report again every 5 seconds, and shows the new summary when it is done", async () => {
    const { server } = await open();
    expect(screen.getByText(OLD_SUMMARY)).toBeInTheDocument();
    await chooseAndSend();
    expect(posts(server.calls)).toHaveLength(1);

    expect(processing()).not.toBeNull();
    expect(processing()!.textContent?.trim()).toBe(TEXT_ZH.processing);
    expect(uploadBlock().contains(processing())).toBe(true);
    // the old summary stays while the PDF is being read; nothing claims success yet
    expect(screen.getByText(OLD_SUMMARY)).toBeInTheDocument();
    expect(screen.getByTestId("detail-summary-source")).toHaveTextContent(/^僅網頁介紹$/);
    expect(toasts()).toHaveLength(0);
    expect(uploadError()).toBeNull();

    const start = detailGets(server.calls);
    await tick(4_000);
    expect(detailGets(server.calls)).toBe(start); // not yet
    await tick(1_100);
    expect(detailGets(server.calls)).toBe(start + 1);
    // still processing: the page did not go back to "loading", the report is still on screen
    expect(screen.getByRole("heading", { name: TITLE })).toBeInTheDocument();
    expect(processing()).not.toBeNull();
    expect(screen.getByText(OLD_SUMMARY)).toBeInTheDocument();
    expect(toasts()).toHaveLength(0);

    server.report = { ...server.report, ...UPLOADED };
    await tick(5_100);
    expect(detailGets(server.calls)).toBe(start + 2);
    expect(processing()).toBeNull();
    expect(screen.getByText(NEW_SUMMARY)).toBeInTheDocument();
    expect(screen.queryByText(OLD_SUMMARY)).toBeNull();
    expect(screen.getByTestId("detail-summary-source")).toHaveTextContent(/^全文$/);
    expect(within(screen.getByTestId("report-pdf")).getByTestId("pdf-open").getAttribute("href")).toBe(`${DETAIL}/pdf`);
    expect(screen.getByTestId("registration-chip")).toHaveTextContent(TEXT_ZH.registration);
    expect(uploadError()).toBeNull();
    // a tick next to the upload and one success toast
    expect(within(uploadBlock()).getByTestId("saved-tick")).toBeInTheDocument();
    expect(toasts()).toHaveLength(1);
    expect(toasts()[0]).toHaveAttribute("data-kind", "report_pdf_uploaded");
    expect(toasts()[0].textContent?.trim()).toBeTruthy();

    // done: no more reading
    await tick(30_000);
    expect(detailGets(server.calls)).toBe(start + 2);
    expect(screen.getByText(NEW_SUMMARY)).toBeInTheDocument();
  });

  it("FG-10 a page opened while the PDF is still being read says 處理中… and keeps reading until it is done", async () => {
    vi.useFakeTimers(FAKE_TIMERS);
    const server = install({ report_upload_status: "processing", download_pending: false, has_pdf: true, pdf_source: "upload", pdf_pages: 12 });
    renderApp(`/reports/${ID}`);
    await settle();
    expect(screen.getByRole("heading", { name: TITLE })).toBeInTheDocument();
    expect(processing()!.textContent?.trim()).toBe(TEXT_ZH.processing);
    expect(screen.getByText(OLD_SUMMARY)).toBeInTheDocument();
    const start = detailGets(server.calls);
    await tick(5_100);
    expect(detailGets(server.calls)).toBe(start + 1);
    await tick(5_100);
    expect(detailGets(server.calls)).toBe(start + 2);
    expect(processing()).not.toBeNull();

    server.report = { ...server.report, ...UPLOADED };
    await tick(5_100);
    expect(detailGets(server.calls)).toBe(start + 3);
    expect(processing()).toBeNull();
    expect(screen.getByText(NEW_SUMMARY)).toBeInTheDocument();
    expect(screen.getByTestId("detail-summary-source")).toHaveTextContent(/^全文$/);
    await tick(30_000);
    expect(detailGets(server.calls)).toBe(start + 3);
  });

  it("FG-10 a report that is not being processed is read once: no 處理中…, no reading again, no toast", async () => {
    vi.useFakeTimers(FAKE_TIMERS);
    const server = install(UPLOADED);
    renderApp(`/reports/${ID}`);
    await settle();
    expect(screen.getByText(NEW_SUMMARY)).toBeInTheDocument();
    expect(processing()).toBeNull();
    expect(toasts()).toHaveLength(0);
    expect(within(uploadBlock()).queryByTestId("saved-tick")).toBeNull();
    const start = detailGets(server.calls);
    expect(start).toBeGreaterThanOrEqual(1);
    await tick(30_000);
    expect(detailGets(server.calls)).toBe(start);
  });

  it("FG-10 a waiting report that nobody uploaded to is not read again either", async () => {
    vi.useFakeTimers(FAKE_TIMERS);
    const server = install();
    renderApp(`/reports/${ID}`);
    await settle();
    expect(processing()).toBeNull();
    const start = detailGets(server.calls);
    await tick(30_000);
    expect(detailGets(server.calls)).toBe(start);
  });

  it("FG-10 leaving the page stops the reading", async () => {
    const { server, view } = await open();
    await chooseAndSend();
    expect(processing()).not.toBeNull();
    await tick(5_100);
    const seen = detailGets(server.calls);
    expect(seen).toBeGreaterThanOrEqual(2);
    view.unmount();
    await tick(60_000);
    expect(detailGets(server.calls)).toBe(seen);
  });
});

describe("uploading the PDF: the processing failed", () => {
  it("FG-23 shows the reason in the danger alert, gives no toast, and keeps the PDF and the old summary", async () => {
    const { server } = await open();
    await chooseAndSend();
    expect(processing()).not.toBeNull();
    const start = detailGets(server.calls);
    server.report = { ...server.report, report_upload_status: "failed", report_upload_error: FAILED_REASON };
    await tick(5_100);
    expect(detailGets(server.calls)).toBe(start + 1);

    expect(processing()).toBeNull();
    const alert = uploadError();
    expect(alert).not.toBeNull();
    expect(alert).toHaveTextContent(FAILED_REASON);
    expect(alert).toHaveClass(...classes(ALERT_DANGER));
    expect(uploadBlock().contains(alert)).toBe(true);
    expect(toasts()).toHaveLength(0);
    expect(within(uploadBlock()).queryByTestId("saved-tick")).toBeNull();
    // the PDF stays, the summary is the old one, nothing says 全文 or 註冊取得 wrongly
    expect(screen.getByTestId("report-pdf")).toBeInTheDocument();
    expect(screen.getByText(OLD_SUMMARY)).toBeInTheDocument();
    expect(screen.getByTestId("detail-summary-source")).toHaveTextContent(/^僅網頁介紹$/);
    expect(screen.queryByTestId("registration-chip")).toBeNull();

    // failed: no more reading, and the alert stays
    await tick(30_000);
    expect(detailGets(server.calls)).toBe(start + 1);
    expect(uploadError()).toHaveTextContent(FAILED_REASON);
    expect(toasts()).toHaveLength(0);
  });

  it("FG-23 a page opened after a failed processing shows the reason at once, and the file can be sent again", async () => {
    await open({ report_upload_status: "failed", report_upload_error: FAILED_REASON, has_pdf: true, pdf_source: "upload", download_pending: false });
    const alert = uploadError();
    expect(alert).toHaveTextContent(FAILED_REASON);
    expect(alert).toHaveClass(...classes(ALERT_DANGER));
    expect(processing()).toBeNull();
    expect(toasts()).toHaveLength(0);
    expect(within(uploadBlock()).getByTestId("report-pdf-file")).toBeInTheDocument();
    await choose(pdfFile());
    expect(submit()).toBeEnabled();
  });

  it("FG-23 a report whose last upload did not fail has no alert", async () => {
    await open(UPLOADED);
    expect(uploadError()).toBeNull();
    expect(processing()).toBeNull();
  });
});

describe("uploading the PDF: refused by the server", () => {
  type Refusal = [number, string, string];
  /** The server's reason is shown, there is no toast, and the chosen file stays. */
  const isShown = async (status: number, code: string, detail: string) => {
    const { server } = await open({}, () => () => json(status, { detail, code }));
    await choose(pdfFile("my-download.pdf"));
    await userEvent.click(submit());
    await waitFor(() => expect(uploadError()).not.toBeNull());
    const alert = uploadError()!;
    expect(alert).toHaveTextContent(detail);
    expect(alert).toHaveClass(...classes(ALERT_DANGER));
    expect(uploadBlock().contains(alert)).toBe(true);
    expect(posts(server.calls)).toHaveLength(1);
    expect(processing()).toBeNull();
    expect(toasts()).toHaveLength(0);
    expect(within(uploadBlock()).queryByTestId("saved-tick")).toBeNull();
    // the chosen file stays, so it can be sent again
    expect(chosenName()).toBe("my-download.pdf");
    await waitFor(() => expect(submit()).toBeEnabled());
    // nothing about the report changed
    expect(screen.getByText(OLD_SUMMARY)).toBeInTheDocument();
    expect(screen.queryByTestId("report-pdf")).toBeNull();
    expect(screen.queryByTestId("registration-chip")).toBeNull();
    expect(errorSpy).toHaveBeenCalled();
  };

  it.each<Refusal>([
    [422, "confidential_filename", "檔名有標示機密（Confidential 或「機密」），已拒絕"],
    [422, "confidential_property", "文件屬性（標題）標示機密，已拒絕"],
  ])("FG-15 a file marked confidential (%i %s): the reason is shown, no toast, the chosen file stays", isShown);

  it.each<Refusal>([
    [415, "unsupported_type", "只收 PDF"],
    [415, "type_mismatch", "副檔名和檔案內容不符"],
  ])("FG-16 a file that is not a PDF (%i %s): the reason is shown, no toast, the chosen file stays", isShown);

  it.each<Refusal>([
    [422, "encrypted", "檔案有密碼保護，請先解除密碼再上傳"],
    [422, "too_many_pages", "PDF 超過 300 頁，已拒絕"],
  ])("FG-17 a protected or too long PDF (%i %s): the reason is shown, no toast, the chosen file stays", isShown);

  it.each<Refusal>([
    [413, "too_large", "檔案超過 75 MB 上限"],
  ])("FG-18 a file that is too large (%i %s): the reason is shown, no toast, the chosen file stays", isShown);

  it.each<Refusal>([
    [422, "report_pdf.not_full_report", "只有 Full Report 可以上傳完整報告 PDF"],
    [409, "report_pdf.internal_report", "內部購買的報告不能再上傳 PDF"],
  ])("FG-20 a report that cannot take a PDF (%i %s): the reason is shown, no toast, the chosen file stays", isShown);

  it.each<Refusal>([
    [409, "busy", "上一份還在處理，請稍候"],
  ])("FG-21 another upload still being processed (%i %s): the reason is shown, no toast, the chosen file stays", isShown);

  it.each<Refusal>([
    [429, "monthly_budget", "本月 AI 花費 US$10.00，已達上限 US$10.00，已停止 AI 呼叫"],
  ])("FG-22 the monthly AI limit (%i %s): the reason is shown, no toast, the chosen file stays", isShown);

  it("FG-19 a PDF that is already saved for another report: the alert names that report", async () => {
    await open({}, () => () => json(409, { detail: "這份 PDF 已經保存在另一篇報告", code: "report_pdf.duplicate", report_id: 12 }));
    await choose(pdfFile());
    await userEvent.click(submit());
    await waitFor(() => expect(uploadError()).not.toBeNull());
    expect(uploadError()).toHaveTextContent(duplicateZh(12));
    expect(uploadError()).toHaveClass(...classes(ALERT_DANGER));
    expect(toasts()).toHaveLength(0);
    expect(processing()).toBeNull();
    expect(chosenName()).toBe("report.pdf");
  });

  it("FG-21 after a refusal the same file can be sent again, and an accepted second try clears the alert", async () => {
    let tries = 0;
    const { server } = await open({}, (s) => (url, init) => {
      tries += 1;
      return tries === 1 ? json(409, { detail: "上一份還在處理，請稍候", code: "busy" }) : accepts(s)(url, init);
    });
    await choose(pdfFile());
    await userEvent.click(submit());
    await waitFor(() => expect(uploadError()).toHaveTextContent("上一份還在處理，請稍候"));
    await waitFor(() => expect(submit()).toBeEnabled());
    await userEvent.click(submit());
    await waitFor(() => expect(processing()).not.toBeNull());
    expect(posts(server.calls)).toHaveLength(2);
    expect(uploadError()).toBeNull();
  });

  it("FG-10 a lost connection is shown in the alert, with no toast", async () => {
    const { server } = await open({}, () => () => {
      throw new TypeError("network down");
    });
    await choose(pdfFile());
    await userEvent.click(submit());
    await waitFor(() => expect(uploadError()).not.toBeNull());
    expect(uploadError()).toHaveTextContent(zh["error.network"]);
    expect(posts(server.calls)).toHaveLength(1);
    expect(toasts()).toHaveLength(0);
    expect(chosenName()).toBe("report.pdf");
    expect(errorSpy).toHaveBeenCalled();
  });

  it("FG-10 an upload that gets no answer is given up after the upload timeout and shown as a failure", async () => {
    const aborted = vi.fn();
    await open({}, () => (_url, init) =>
      new Promise<Response>((_resolve, reject) =>
        init.signal?.addEventListener("abort", () => {
          aborted();
          reject(init.signal?.reason ?? new DOMException("aborted", "AbortError"));
        }),
      ),
    );
    await choose(pdfFile());
    vi.useFakeTimers(FAKE_TIMERS);
    fireEvent.click(submit());
    await settle();
    expect(submit()).toBeDisabled();
    await tick(UPLOAD_TIMEOUT_MS - 1_000);
    expect(aborted).not.toHaveBeenCalled();
    expect(uploadError()).toBeNull();
    await tick(1_500);
    expect(aborted).toHaveBeenCalled();
    expect(uploadError()).toHaveTextContent(zh["error.timeout"]);
    expect(toasts()).toHaveLength(0);
    expect(submit()).toBeEnabled();
    expect(chosenName()).toBe("report.pdf");
    expect(errorSpy).toHaveBeenCalled();
  });
});

describe("uploading the PDF: checked in the browser before sending", () => {
  it.each(["report.docx", "report.pdf.exe", "report", "report.pdfx"])("FG-16 a file that is not named .pdf (%s) is refused here and nothing is sent", async (name) => {
    const { server } = await open();
    await chooseAndTry(new File(["not a pdf"], name, { type: "application/octet-stream" }));
    await waitFor(() => expect(uploadError()).not.toBeNull());
    expect(uploadError()!.textContent?.trim()).toBe(TEXT_ZH.notPdf);
    expect(uploadError()).toHaveClass(...classes(ALERT_DANGER));
    expect(posts(server.calls)).toHaveLength(0);
    expect(processing()).toBeNull();
    expect(toasts()).toHaveLength(0);
  });

  it("FG-18 a file over the upload limit is refused here and nothing is sent", async () => {
    const { server } = await open();
    await chooseAndTry(sizedFile("big.pdf", MAX_UPLOAD_BYTES + 1));
    await waitFor(() => expect(uploadError()).not.toBeNull());
    expect(uploadError()!.textContent?.trim()).toBe(zh["upload.file_too_large"]);
    expect(uploadError()).toHaveClass(...classes(ALERT_DANGER));
    expect(posts(server.calls)).toHaveLength(0);
    expect(processing()).toBeNull();
  });

  it("FG-18 a file of exactly the limit, and a name in capitals, are sent", async () => {
    const { server } = await open();
    await chooseAndTry(sizedFile("REPORT.PDF", MAX_UPLOAD_BYTES));
    await waitFor(() => expect(posts(server.calls)).toHaveLength(1));
    expect(uploadError()).toBeNull();
  });

  it("FG-16 choosing a good PDF after a refused one clears the alert", async () => {
    const { server } = await open();
    await chooseAndTry(new File(["not a pdf"], "report.docx"));
    await waitFor(() => expect(uploadError()).not.toBeNull());
    await choose(pdfFile());
    await waitFor(() => expect(uploadError()).toBeNull());
    expect(submit()).toBeEnabled();
    expect(posts(server.calls)).toHaveLength(0);
  });
});

describe("uploading the PDF: English (part C)", () => {
  it("FG-25 the processing line says Processing… and the success toast is in English", async () => {
    const { server } = await open({}, undefined, "en");
    await chooseAndSend();
    expect(processing()!.textContent?.trim()).toBe(TEXT_EN.processing);
    expect(uploadBlock().textContent).not.toMatch(CJK);
    server.report = { ...server.report, ...UPLOADED };
    await tick(5_100);
    expect(processing()).toBeNull();
    expect(toasts()).toHaveLength(1);
    expect(toasts()[0].textContent?.trim()).toBeTruthy();
    expect(toasts()[0].textContent).not.toMatch(CJK);
    expect(screen.getByTestId("registration-chip")).toHaveTextContent(TEXT_EN.registration);
  });

  it.each([
    [422, "confidential_filename"],
    [422, "encrypted"],
    [422, "report_pdf.not_full_report"],
    [409, "report_pdf.internal_report"],
    [409, "busy"],
  ])("FG-25 a refusal (%i %s) is shown in English", async (status, code) => {
    await open({}, () => () => json(status, { detail: "伺服器的中文原因", code }), "en");
    await choose(pdfFile());
    await userEvent.click(submit());
    await waitFor(() => expect(uploadError()).not.toBeNull());
    expect(uploadError()!.textContent?.trim()).toBeTruthy();
    expect(uploadError()!.textContent).not.toMatch(CJK);
  });

  it("FG-25 the duplicate refusal names the other report in English", async () => {
    await open({}, () => () => json(409, { detail: "這份 PDF 已經保存在另一篇報告", code: "report_pdf.duplicate", report_id: 12 }), "en");
    await choose(pdfFile());
    await userEvent.click(submit());
    await waitFor(() => expect(uploadError()).not.toBeNull());
    expect(uploadError()).toHaveTextContent(duplicateEn(12));
    expect(uploadError()!.textContent).not.toMatch(CJK);
  });

  it("FG-25 the checks made in the browser answer in English", async () => {
    await open({}, undefined, "en");
    await chooseAndTry(new File(["not a pdf"], "report.docx"));
    await waitFor(() => expect(uploadError()).not.toBeNull());
    expect(uploadError()!.textContent?.trim()).toBe(TEXT_EN.notPdf);
    await chooseAndTry(sizedFile("big.pdf", MAX_UPLOAD_BYTES + 1));
    await waitFor(() => expect(uploadError()!.textContent?.trim()).toBe(en["upload.file_too_large"]));
  });

  it("FG-25 both catalogs have the texts of the success toast, for one upload and for several", () => {
    for (const catalog of [zh, en] as unknown as Record<string, string>[]) {
      expect(catalog["toast.report_pdf_uploaded"]?.trim(), "toast.report_pdf_uploaded").toBeTruthy();
      expect(catalog["toast.report_pdf_uploaded_n"], "toast.report_pdf_uploaded_n").toContain("{n}");
    }
    const english = en as unknown as Record<string, string>;
    expect(english["toast.report_pdf_uploaded"] ?? "").not.toMatch(CJK);
    expect(english["toast.report_pdf_uploaded_n"] ?? "").not.toMatch(CJK);
  });
});
