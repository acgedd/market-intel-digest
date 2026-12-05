/** s20 review fixes: list retry, client file checks, lost-answer hint, late-failure logging, hints and status lines. */
import { act, fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { errorMessage } from "../lib/api";
import { ME, installFetch, json, type FakeCall, type FakeHandler } from "../test/fakeFetch";
import { renderApp } from "../test/renderApp";
import { OPTIONS, curation, curationItem, curationPage, detail } from "../test/samples";
import type { ReportDetail } from "../lib/types";
import { MAX_UPLOAD_BYTES, fileProblem } from "./UploadPage";

const FAKE_TIMERS: Parameters<typeof vi.useFakeTimers>[0] = { toFake: ["setTimeout", "clearTimeout", "setInterval", "clearInterval"] };

let errorSpy: ReturnType<typeof vi.spyOn>;
beforeEach(() => {
  vi.spyOn(console, "warn").mockImplementation(() => {});
  errorSpy = vi.spyOn(console, "error").mockImplementation(() => {});
});
afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

const field = (label: string) => screen.getByLabelText(new RegExp(`^${label}`));
const confirmBox = () => screen.getByRole("checkbox", { name: /確認不是 Confidential/ });
const submitButton = () => screen.getByRole("button", { name: /^上傳$/ });
const alertText = () =>
  screen
    .queryAllByRole("alert")
    .map((a) => a.textContent ?? "")
    .join(" ");
const tick = (ms: number) =>
  act(async () => {
    await vi.advanceTimersByTimeAsync(ms);
  });
const listCalls = (calls: FakeCall[]) => calls.filter((c) => c.method === "GET" && c.url.pathname === "/api/uploads").length;

function setup(extra: Record<string, FakeHandler> = {}): FakeCall[] {
  return installFetch({
    "GET /api/auth/me": () => json(200, ME),
    "GET /api/uploads": () => json(200, { items: [] }),
    ...extra,
  });
}

async function fillForm(file: File, published = "2026-10-01") {
  const user = userEvent.setup({ applyAccept: false });
  await user.upload(field("檔案"), file);
  await user.type(field("標題"), "2027 報告");
  await user.type(field("發布單位"), "Example Research");
  await user.type(field("授權範圍"), "僅限公司內部閱讀");
  fireEvent.change(field("發布日期"), { target: { value: published } });
  return user;
}
const pdf = () => new File(["%PDF-1.4 fake"], "report.pdf", { type: "application/pdf" });
const postCalls = (calls: FakeCall[]) => calls.filter((c) => c.method === "POST" && c.url.pathname === "/api/uploads");

describe("fileProblem (client-side checks)", () => {
  const sized = (name: string, size: number) => {
    const f = new File(["x"], name);
    Object.defineProperty(f, "size", { value: size });
    return f;
  };
  it("accepts pdf, docx, pptx, xlsx in any letter case", () => {
    for (const n of ["a.pdf", "a.DOCX", "a.Pptx", "a.xlsx"]) expect(fileProblem(sized(n, 10))).toBeNull();
  });
  it("75 MiB is the limit: exactly 75 MiB passes, one byte more is refused", () => {
    expect(MAX_UPLOAD_BYTES).toBe(75 * 1024 * 1024);
    expect(fileProblem(sized("a.pdf", MAX_UPLOAD_BYTES))).toBeNull();
    expect(fileProblem(sized("a.pdf", MAX_UPLOAD_BYTES + 1))).toBe("檔案超過 75 MB 上限");
  });
  it("an empty file is refused", () => {
    expect(fileProblem(sized("a.pdf", 0))).toBe("檔案是空的");
  });
  it("other extensions are refused with the reason (old formats, macros, anything else, none)", () => {
    expect(fileProblem(sized("a.doc", 10))).toBe("請另存成 .docx 再上傳");
    expect(fileProblem(sized("a.ppt", 10))).toBe("請另存成 .pptx 再上傳");
    expect(fileProblem(sized("a.xls", 10))).toBe("請另存成 .xlsx 再上傳");
    expect(fileProblem(sized("a.docm", 10))).toBe("不接受含巨集的檔案");
    expect(fileProblem(sized("a.txt", 10))).toBe("只支援 PDF、PowerPoint、Word、Excel");
    expect(fileProblem(sized("noextension", 10))).toBe("只支援 PDF、PowerPoint、Word、Excel");
  });
  it("413 without a JSON body (a proxy page) gets the 75 MB message; a JSON detail still wins", () => {
    expect(errorMessage(413, undefined)).toContain("75 MB");
    expect(errorMessage(413, { detail: "超過 1,000 篇" })).toBe("超過 1,000 篇");
  });
});

describe("UploadPage review fixes", () => {
  it("a file with a refused extension is named at once and nothing is sent", async () => {
    const calls = setup();
    renderApp("/upload");
    await screen.findByRole("heading", { name: "上傳" });
    const user = await fillForm(new File(["hello"], "notes.txt", { type: "text/plain" }));
    expect(alertText()).toContain("只支援 PDF、PowerPoint、Word、Excel");
    await user.click(confirmBox());
    await user.click(submitButton());
    expect(postCalls(calls)).toHaveLength(0);
    expect(alertText()).toContain("只支援 PDF、PowerPoint、Word、Excel");
  });

  it("an empty file is refused in the browser", async () => {
    const calls = setup();
    renderApp("/upload");
    await screen.findByRole("heading", { name: "上傳" });
    const user = await fillForm(new File([], "empty.pdf"));
    await user.click(confirmBox());
    await user.click(submitButton());
    expect(postCalls(calls)).toHaveLength(0);
    expect(alertText()).toContain("檔案是空的");
  });

  it("a file over 75 MB is refused in the browser", async () => {
    const calls = setup();
    renderApp("/upload");
    await screen.findByRole("heading", { name: "上傳" });
    const big = pdf();
    Object.defineProperty(big, "size", { value: MAX_UPLOAD_BYTES + 1 });
    const user = await fillForm(big);
    await user.click(confirmBox());
    await user.click(submitButton());
    expect(postCalls(calls)).toHaveLength(0);
    expect(alertText()).toContain("檔案超過 75 MB 上限");
  });

  it("a date in the future is refused in the browser; the date input has max = today", async () => {
    const calls = setup();
    renderApp("/upload");
    await screen.findByRole("heading", { name: "上傳" });
    const max = field("發布日期").getAttribute("max");
    expect(max).toMatch(/^\d{4}-\d{2}-\d{2}$/);
    const user = await fillForm(pdf(), "2999-01-01");
    await user.click(confirmBox());
    await user.click(submitButton());
    expect(postCalls(calls)).toHaveLength(0);
    expect(alertText()).toContain("發布日期不能晚於今天");
  });

  it("shows why the button is disabled while 確認不是 Confidential is not ticked", async () => {
    setup();
    renderApp("/upload");
    await screen.findByRole("heading", { name: "上傳" });
    expect(submitButton()).toBeDisabled();
    expect(screen.getByText(/請先勾選「確認不是 Confidential」/)).toBeInTheDocument();
    await userEvent.click(confirmBox());
    expect(screen.queryByText(/請先勾選「確認不是 Confidential」/)).toBeNull();
  });

  it("after a successful upload a status line says 已上傳，處理中; 上傳中 is a status region while sending", async () => {
    let release: (r: Response) => void = () => {};
    setup({ "POST /api/uploads": () => new Promise<Response>((resolve) => (release = resolve)) });
    renderApp("/upload");
    await screen.findByRole("heading", { name: "上傳" });
    const user = await fillForm(pdf());
    await user.click(confirmBox());
    await user.click(submitButton());
    const sending = await screen.findByText(/請不要關閉這一頁/);
    expect(sending).toHaveAttribute("role", "status");
    await act(async () => release(json(202, { id: 9 })));
    await waitFor(() => expect(screen.getByRole("status")).toHaveTextContent("已上傳，處理中"));
  });

  it("a lost answer (timeout) reloads the recent list and tells the user to look there before retrying", async () => {
    let posted = false;
    const calls = setup({
      "GET /api/uploads": () => json(200, { items: posted ? [{ id: 5, title: "2027 報告", uploaded_at: "2026-12-05T03:04:05Z", upload_status: "processing", upload_error: null }] : [] }),
      "POST /api/uploads": (_url, init) =>
        new Promise<Response>((_resolve, reject) => {
          posted = true; // the server got it, only the answer is lost
          init.signal?.addEventListener("abort", () => reject(init.signal?.reason ?? new DOMException("aborted", "AbortError")));
        }),
    });
    renderApp("/upload");
    await screen.findByRole("heading", { name: "上傳" });
    const user = await fillForm(pdf());
    await user.click(confirmBox());
    const before = listCalls(calls);
    vi.useFakeTimers(FAKE_TIMERS);
    fireEvent.click(submitButton());
    await tick(121_000);
    expect(alertText()).toContain("請先看下方「最近上傳」，確認沒有送出再重試");
    expect(listCalls(calls)).toBeGreaterThan(before);
    expect(screen.getByTestId("upload-row")).toHaveTextContent("處理中");
  });

  it("a plain rejection (422) shows the server text without the lost-answer hint", async () => {
    setup({ "POST /api/uploads": () => json(422, { detail: "標題太長", code: "bad" }) });
    renderApp("/upload");
    await screen.findByRole("heading", { name: "上傳" });
    const user = await fillForm(pdf());
    await user.click(confirmBox());
    await user.click(submitButton());
    await waitFor(() => expect(alertText()).toContain("標題太長"));
    expect(alertText()).not.toContain("最近上傳」，確認");
  });

  it("a failure after the user left the page is still logged", async () => {
    let fail: (r: Response) => void = () => {};
    setup({ "POST /api/uploads": () => new Promise<Response>((resolve) => (fail = resolve)) });
    const view = renderApp("/upload");
    await screen.findByRole("heading", { name: "上傳" });
    const user = await fillForm(pdf());
    await user.click(confirmBox());
    await user.click(submitButton());
    await screen.findByText(/請不要關閉這一頁/);
    view.unmount();
    errorSpy.mockClear();
    await act(async () => fail(json(500, { detail: "伺服器錯誤" })));
    await waitFor(() => expect(errorSpy.mock.calls.some((c: unknown[]) => String(c[0]).includes("[upload] upload failed"))).toBe(true));
  });
});

describe("UploadPage recent list retry", () => {
  it("a list that failed to load on the first try is tried again every 5 s until it works", async () => {
    vi.useFakeTimers(FAKE_TIMERS);
    let n = 0;
    const calls = setup({
      "GET /api/uploads": () => {
        n += 1;
        if (n <= 2) return json(500, { detail: "資料庫忙碌中" });
        return json(200, { items: [{ id: 5, title: "好了", uploaded_at: "2026-12-05T03:04:05Z", upload_status: "done", upload_error: null }] });
      },
    });
    renderApp("/upload");
    await tick(0);
    await tick(0);
    expect(alertText()).toContain("資料庫忙碌中");
    const first = listCalls(calls);
    await tick(5_100);
    expect(listCalls(calls)).toBe(first + 1);
    await tick(5_100);
    expect(listCalls(calls)).toBe(first + 2);
    expect(screen.getByTestId("upload-row")).toHaveTextContent("好了");
    expect(alertText()).not.toContain("資料庫忙碌中");
    await tick(30_000);
    expect(listCalls(calls)).toBe(first + 2); // loaded and nothing processing: polling stops
  });
});

describe("U-08 / D14 labels for uploaded reports", () => {
  const uploaded = (id: number, extra: Record<string, unknown>) => ({
    ...detail(id, { title: "上傳報告", url: "upload://abc", source_domain: "" }),
    source_type: "upload",
    license_scope: "僅限內部",
    sharepoint_url: null,
    ...extra,
  });

  function detailServer(report: unknown) {
    installFetch({
      "GET /api/auth/me": () => json(200, ME),
      "GET /api/reports/filters": () => json(200, OPTIONS),
      "GET /api/reports/7": () => json(200, report as ReportDetail),
      "GET /api/reports/7/curation": () => json(200, { curation: curation(7, { internal_only: true }), history: [] }),
    });
  }

  it("the detail page of an uploaded 低 report says AI 判斷相關度低, and every upload says 內部購買，僅限內部使用", async () => {
    detailServer(uploaded(7, { relevance_level: "低" }));
    renderApp("/reports/7");
    await screen.findByRole("heading", { name: "上傳報告" });
    expect(screen.getByText("AI 判斷相關度低")).toBeInTheDocument();
    expect(screen.getByText("內部購買，僅限內部使用")).toBeInTheDocument();
  });

  it("an uploaded 高 report has no 相關度低 label", async () => {
    detailServer(uploaded(7, { relevance_level: "高" }));
    renderApp("/reports/7");
    await screen.findByRole("heading", { name: "上傳報告" });
    expect(screen.queryByText("AI 判斷相關度低")).toBeNull();
    expect(screen.getByText("內部購買，僅限內部使用")).toBeInTheDocument();
  });

  it("a collected 低 report gets neither label", async () => {
    detailServer({ ...detail(7, { title: "上傳報告" }), relevance_level: "低" });
    renderApp("/reports/7");
    await screen.findByRole("heading", { name: "上傳報告" });
    expect(screen.queryByText("AI 判斷相關度低")).toBeNull();
    expect(screen.queryByText("內部購買，僅限內部使用")).toBeNull();
  });

  it("an upload without a license scope shows a dash, not an empty cell", async () => {
    detailServer(uploaded(7, { license_scope: "" }));
    renderApp("/reports/7");
    await screen.findByRole("heading", { name: "上傳報告" });
    const row = screen.getByText("授權範圍", { selector: "dt" }).parentElement!;
    expect(within(row).getByText("—")).toBeInTheDocument();
  });

  it("the curation page marks an uploaded 低 report with AI 判斷相關度低 (once), a collected one not", async () => {
    installFetch({
      "GET /api/auth/me": () => json(200, ME),
      "GET /api/reports/filters": () => json(200, OPTIONS),
      "GET /api/curation/reports": () =>
        json(
          200,
          curationPage([
            curationItem(1, { title: "上傳的", relevance_level: "低", source_type: "upload", curation: curation(1, { internal_only: true }) }),
            curationItem(2, { title: "蒐集的", relevance_level: "低" }),
          ]),
        ),
    });
    renderApp("/curate?hidden=1");
    const rows = await screen.findAllByTestId("curate-row");
    expect(within(rows[0]).getAllByText("AI 判斷相關度低")).toHaveLength(1);
    expect(within(rows[0]).getAllByText("內部購買，僅限內部使用")).toHaveLength(1);
    expect(within(rows[1]).queryByText("AI 判斷相關度低")).toBeNull();
  });
});
