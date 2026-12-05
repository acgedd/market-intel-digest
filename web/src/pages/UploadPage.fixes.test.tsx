/** s20 review fixes: list retry, client file checks, lost-answer hint, late-failure logging, hints and status lines. */
import { act, fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { errorMessage } from "../lib/api";
import { ME, installFetch, json, type FakeCall, type FakeHandler } from "../test/fakeFetch";
import { renderApp } from "../test/renderApp";
import { OPTIONS, curation, curationItem, curationPage, detail } from "../test/samples";
import type { ReportDetail } from "../lib/types";
import { MAX_UPLOAD_BYTES, fileProblem, todayInTaipei } from "./UploadPage";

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

describe("s20 low issues (UI redesign)", () => {
  const LOST = "確認沒有送出";

  it("s20-low-1 a refused file is shown once, not both under the file input and again in the form alert", async () => {
    setup();
    renderApp("/upload");
    await screen.findByRole("heading", { name: "上傳" });
    const user = await fillForm(new File(["hello"], "notes.txt", { type: "text/plain" }));
    await user.click(confirmBox());
    await user.click(submitButton());
    expect(screen.getAllByText("只支援 PDF、PowerPoint、Word、Excel")).toHaveLength(1);
  });

  it("s20-low-2 choosing a different file clears the old server error and the lost-answer hint", async () => {
    setup({ "POST /api/uploads": () => json(500, { detail: "伺服器錯誤", code: "boom" }) });
    renderApp("/upload");
    await screen.findByRole("heading", { name: "上傳" });
    const user = await fillForm(pdf());
    await user.click(confirmBox());
    await user.click(submitButton());
    await waitFor(() => expect(alertText()).toContain("伺服器錯誤"));
    expect(alertText()).toContain(LOST);
    await user.upload(field("檔案"), new File(["%PDF-1.4 other"], "other.pdf", { type: "application/pdf" }));
    expect(alertText()).not.toContain("伺服器錯誤");
    expect(alertText()).not.toContain(LOST);
  });

  it("s20-low-2 choosing a different file also clears a missing-fields error", async () => {
    setup();
    renderApp("/upload");
    await screen.findByRole("heading", { name: "上傳" });
    const user = userEvent.setup({ applyAccept: false });
    await user.click(confirmBox());
    await user.click(submitButton());
    expect(alertText()).toContain("請填寫");
    await user.upload(field("檔案"), pdf());
    expect(alertText()).not.toContain("請填寫");
  });

  it.each<[number, string]>([
    [501, "伺服器沒有設定 AI key"],
    [503, "系統忙碌"],
  ])("s20-low-3 a %i refusal shows the refusal and no 確認沒送出 hint", async (status, shown) => {
    setup({ "POST /api/uploads": () => json(status, { detail: "伺服器沒有設定 AI key", code: "refused" }) });
    renderApp("/upload");
    await screen.findByRole("heading", { name: "上傳" });
    const user = await fillForm(pdf());
    await user.click(confirmBox());
    await user.click(submitButton());
    await waitFor(() => expect(alertText()).toContain(shown));
    expect(alertText()).not.toContain(LOST);
  });

  it.each<[string, () => Response | Promise<Response>]>([
    ["500", () => json(500, { detail: "伺服器錯誤", code: "boom" })],
    ["502", () => json(502, { detail: "壞的閘道", code: "bad_gateway" })],
    ["504", () => json(504, { detail: "閘道逾時", code: "gateway_timeout" })],
    ["a lost connection (status 0)", () => Promise.reject(new TypeError("Failed to fetch"))],
  ])("s20-low-3 %s (the answer may be lost) still shows the 確認沒送出 hint", async (_name, handler) => {
    setup({ "POST /api/uploads": handler });
    renderApp("/upload");
    await screen.findByRole("heading", { name: "上傳" });
    const user = await fillForm(pdf());
    await user.click(confirmBox());
    await user.click(submitButton());
    await waitFor(() => expect(alertText()).toContain(LOST));
  });

  it("s20-low-4 only the status text of each upload (處理中, 完成, 失敗) is an aria-live region; the list and the loading text are not", async () => {
    const row = (id: number, upload_status: string, upload_error: string | null = null) => ({
      id,
      title: `報告${id}`,
      uploaded_at: "2026-12-05T03:04:05Z",
      upload_status,
      upload_error,
    });
    setup({ "GET /api/uploads": () => json(200, { items: [row(1, "processing"), row(2, "done"), row(3, "failed", "摘要失敗")] }) });
    renderApp("/upload");
    const rows = await screen.findAllByTestId("upload-row");
    for (const [i, text] of ["處理中", "完成", "失敗"].entries()) {
      const label = within(rows[i]).getByText(text);
      expect(label).toHaveAttribute("aria-live", "polite");
    }
    // nothing else in the row, and not the list around it, is live: the first load is not read out row by row
    expect(within(rows[0]).getByText("報告1").closest("[aria-live]")).toBeNull();
    expect(rows[0].parentElement?.closest("[aria-live]")).toBeNull();
    expect(rows[0].closest("[aria-live]")).toBeNull();
  });

  it("s20-low-4 the loading placeholder is not announced", async () => {
    setup({ "GET /api/uploads": () => new Promise<Response>(() => {}) });
    renderApp("/upload");
    const loading = await screen.findByText("載入中…");
    expect(loading.closest("[aria-live]")).toBeNull();
  });

  it("s20-low-5 todayInTaipei: 15:59:59Z is still the same Taipei day, 16:00:00Z is the next (any machine time zone)", () => {
    expect(todayInTaipei(new Date("2026-12-05T15:59:59Z"))).toBe("2026-12-05");
    expect(todayInTaipei(new Date("2026-12-05T16:00:00Z"))).toBe("2026-12-06");
    expect(todayInTaipei(new Date("2026-12-31T16:00:00Z"))).toBe("2027-01-01");
    expect(todayInTaipei(new Date("2026-03-01T00:00:00Z"))).toBe("2026-03-01");
  });

  it("s20-low-5 the date input max and the future-date check follow the Taipei day around midnight", async () => {
    vi.useFakeTimers({ toFake: ["Date"] });
    vi.setSystemTime(new Date("2026-12-05T15:59:59Z"));
    const calls = setup();
    renderApp("/upload");
    await screen.findByRole("heading", { name: "上傳" });
    expect(field("發布日期").getAttribute("max")).toBe("2026-12-05");
    const user = await fillForm(pdf(), "2026-12-06");
    await user.click(confirmBox());
    await user.click(submitButton());
    expect(postCalls(calls)).toHaveLength(0);
    expect(alertText()).toContain("發布日期不能晚於今天");
  });

  it("s20-low-5 one second later (Taipei midnight) the next day is allowed", async () => {
    vi.useFakeTimers({ toFake: ["Date"] });
    vi.setSystemTime(new Date("2026-12-05T16:00:00Z"));
    const calls = setup({ "POST /api/uploads": () => json(202, { id: 9 }) });
    renderApp("/upload");
    await screen.findByRole("heading", { name: "上傳" });
    expect(field("發布日期").getAttribute("max")).toBe("2026-12-06");
    const user = await fillForm(pdf(), "2026-12-06");
    await user.click(confirmBox());
    await user.click(submitButton());
    await waitFor(() => expect(postCalls(calls)).toHaveLength(1));
  });
});
