/**
 * s20 上傳頁 (/upload), scenario ids U-xx from docs/features/s20_upload.feature. Written before the page exists:
 * every test here fails until UploadPage is built. The page is reached through the app router (renderApp), so a
 * missing page file cannot break the other test files.
 *
 * What these tests rely on (the implementation must provide):
 *   - labels (regex, so a trailing 「*」 or hint is fine): 檔案, 標題, 發布單位, 發布日期, 授權範圍, SharePoint 連結
 *   - a checkbox named 確認不是 Confidential and a submit button named 上傳
 *   - errors in role="alert" (one or more); a field the form cannot send without is named in that text
 *   - the recent list: heading 最近上傳, one data-testid="upload-row" per upload
 *   - POST /api/uploads through lib/api.ts (FormData body, X-MIR-Request: 1, no hand-set Content-Type, 120 s timeout)
 */
import { act, fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { formatDateTime } from "../lib/format";
import { ME, installFetch, json, type FakeCall, type FakeHandler } from "../test/fakeFetch";
import { renderApp } from "../test/renderApp";

let errorSpy: ReturnType<typeof vi.spyOn>;
beforeEach(() => {
  vi.spyOn(console, "warn").mockImplementation(() => {});
  errorSpy = vi.spyOn(console, "error").mockImplementation(() => {});
});
afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

interface UploadRow {
  id: number;
  title: string;
  uploaded_at: string;
  upload_status: "processing" | "done" | "failed";
  upload_error: string | null;
}

function uploadRow(id: number, change: Partial<UploadRow> = {}): UploadRow {
  return {
    id,
    title: `購買報告 ${id}`,
    uploaded_at: "2026-12-05T03:04:05Z",
    upload_status: "done",
    upload_error: null,
    ...change,
  };
}

function setup(extra: Record<string, FakeHandler> = {}, items: UploadRow[] = []): FakeCall[] {
  return installFetch({
    "GET /api/auth/me": () => json(200, ME),
    "GET /api/uploads": () => json(200, { items }),
    ...extra,
  });
}

const FIELD_LABELS = ["檔案", "標題", "發布單位", "發布日期", "授權範圍"] as const;
type Field = (typeof FIELD_LABELS)[number];

const pdf = () => new File(["%PDF-1.4 fake"], "report.pdf", { type: "application/pdf" });
const field = (label: string) => screen.getByLabelText(new RegExp(`^${label}`));
const confirmBox = () => screen.getByRole("checkbox", { name: /確認不是 Confidential/ });
const submitButton = () => screen.getByRole("button", { name: /^上傳$/ });
const alertText = () =>
  screen
    .queryAllByRole("alert")
    .map((a) => a.textContent ?? "")
    .join(" ");

/** Fill the whole form (all required fields, not yet the checkbox); `skip` leaves one field empty. */
async function fillForm(skip?: Field, over: Partial<Record<Field | "SharePoint 連結", string>> = {}) {
  const user = userEvent.setup();
  if (skip !== "檔案") await user.upload(field("檔案"), pdf());
  const texts: [Field, string][] = [
    ["標題", "2027 工業乙太網路市場報告"],
    ["發布單位", "Example Research"],
    ["授權範圍", "僅限公司內部閱讀，不得轉寄"],
  ];
  for (const [label, value] of texts) {
    if (skip === label) continue;
    await user.type(field(label), over[label] ?? value);
  }
  if (skip !== "發布日期") fireEvent.change(field("發布日期"), { target: { value: over["發布日期"] ?? "2026-10-01" } });
  if (over["SharePoint 連結"]) await user.type(field("SharePoint 連結"), over["SharePoint 連結"]);
  return user;
}

const postCalls = (calls: FakeCall[]) => calls.filter((c) => c.method === "POST" && c.url.pathname === "/api/uploads");

describe("UploadPage form", () => {
  it("U-39 the 上傳 page opens from the menu: a link, a form, no 尚未開放", async () => {
    setup();
    renderApp("/upload");
    expect(await screen.findByRole("heading", { name: "上傳" })).toBeInTheDocument();
    expect(field("檔案")).toBeInTheDocument();
    expect(submitButton()).toBeInTheDocument();
    expect(screen.queryByText("這個功能尚未開放。")).toBeNull();
    expect(screen.queryByText("尚未開放")).toBeNull();
    expect(screen.getByRole("link", { name: "上傳" })).toHaveAttribute("href", "/upload");
  });

  it("U-12 the 上傳 button stays disabled until 確認不是 Confidential is checked, even with every field filled", async () => {
    const calls = setup();
    renderApp("/upload");
    await screen.findByRole("heading", { name: "上傳" });
    const user = await fillForm();
    expect(confirmBox()).not.toBeChecked();
    expect(submitButton()).toBeDisabled();
    await user.click(submitButton());
    expect(postCalls(calls)).toHaveLength(0);

    await user.click(confirmBox());
    expect(submitButton()).toBeEnabled();
    await user.click(confirmBox());
    expect(submitButton()).toBeDisabled();
    expect(postCalls(calls)).toHaveLength(0);
  });

  it.each(FIELD_LABELS)("U-14 a missing 「%s」 is not sent and the page points at that field", async (missing) => {
    const calls = setup();
    renderApp("/upload");
    await screen.findByRole("heading", { name: "上傳" });
    const user = await fillForm(missing);
    await user.click(confirmBox());
    await user.click(submitButton());
    expect(postCalls(calls)).toHaveLength(0);
    expect(alertText()).toContain(missing);
  });

  it("U-14 a whitespace-only 標題 counts as missing", async () => {
    const calls = setup();
    renderApp("/upload");
    await screen.findByRole("heading", { name: "上傳" });
    const user = await fillForm(undefined, { 標題: "   " });
    await user.click(confirmBox());
    await user.click(submitButton());
    expect(postCalls(calls)).toHaveLength(0);
    expect(alertText()).toContain("標題");
  });

  it("U-01 a good form sends multipart with the cross-site header, then the new upload shows as 處理中", async () => {
    let posted = false;
    const rows = () => (posted ? [uploadRow(31, { title: "2027 工業乙太網路市場報告", upload_status: "processing" })] : []);
    const calls = setup({
      "POST /api/uploads": () => {
        posted = true;
        return json(202, { id: 31, upload_status: "processing" });
      },
      "GET /api/uploads": () => json(200, { items: rows() }),
    });
    renderApp("/upload");
    await screen.findByRole("heading", { name: "上傳" });
    const user = await fillForm(undefined, { "SharePoint 連結": "https://contoso.sharepoint.com/sites/x/a.pdf" });
    await user.click(confirmBox());
    await user.click(submitButton());

    const row = await screen.findByTestId("upload-row");
    expect(row).toHaveTextContent("2027 工業乙太網路市場報告");
    expect(row).toHaveTextContent("處理中");

    const [post] = postCalls(calls);
    expect(post).toBeDefined();
    const headers = new Headers(post.init.headers);
    expect(headers.get("X-MIR-Request")).toBe("1");
    expect(headers.get("Content-Type")).toBeNull(); // the browser adds multipart/form-data with its boundary
    const body = post.init.body;
    expect(body).toBeInstanceOf(FormData);
    const form = body as FormData;
    expect((form.get("file") as File).name).toBe("report.pdf");
    expect(form.get("title")).toBe("2027 工業乙太網路市場報告");
    expect(form.get("publisher")).toBe("Example Research");
    expect(form.get("published_at")).toBe("2026-10-01");
    expect(form.get("license_scope")).toBe("僅限公司內部閱讀，不得轉寄");
    expect(form.get("sharepoint_url")).toBe("https://contoso.sharepoint.com/sites/x/a.pdf");
    expect(form.get("confirm_not_confidential")).toBe("true");
  });

  it.each<[string, number, string, string]>([
    ["U-15", 422, "future_date", "發布日期不能晚於今天"],
    ["U-16", 422, "invalid_field", "授權範圍最多 500 字"],
    ["U-17", 422, "bad_sharepoint_url", "SharePoint 連結只接受 https 開頭的 sharepoint.com 連結"],
    ["U-18", 413, "too_large", "檔案超過 75 MB 上限"],
    ["U-20", 415, "old_format", "請另存成 .docx 再上傳"],
    ["U-09", 422, "confidential_filename", "檔名標示機密，系統不處理 Confidential 文件"],
    ["U-27", 409, "duplicate", "這份檔案已經上傳過（#120）"],
    ["U-29", 409, "busy", "上一份還在處理，請稍候"],
    ["U-30", 501, "no_ai_key", "伺服器沒有設定 AI key"],
    ["U-31", 429, "monthly_budget", "本月 AI 花費已到上限"],
  ])("%s the server's refusal (%i %s) is shown on screen and logged, and the form keeps what was typed", async (_id, status, code, detail) => {
    setup({ "POST /api/uploads": () => json(status, { detail, code }) });
    renderApp("/upload");
    await screen.findByRole("heading", { name: "上傳" });
    const user = await fillForm();
    await user.click(confirmBox());
    await user.click(submitButton());

    await waitFor(() => expect(alertText()).toContain(detail));
    expect(errorSpy).toHaveBeenCalled();
    expect(field("標題")).toHaveValue("2027 工業乙太網路市場報告");
    expect(confirmBox()).toBeChecked();
  });

  it("U-27 a 409 duplicate with a report_id still shows the server's text (and nothing is added to the list)", async () => {
    setup({ "POST /api/uploads": () => json(409, { detail: "這份檔案已經上傳過（#120）", code: "duplicate", report_id: 120 }) });
    renderApp("/upload");
    await screen.findByRole("heading", { name: "上傳" });
    const user = await fillForm();
    await user.click(confirmBox());
    await user.click(submitButton());
    await waitFor(() => expect(alertText()).toContain("這份檔案已經上傳過（#120）"));
    expect(screen.queryAllByTestId("upload-row")).toHaveLength(0);
  });

  it("U-12 a 422 not_confirmed from the server (called around the page) is shown too", async () => {
    setup({ "POST /api/uploads": () => json(422, { detail: "請勾選「確認不是 Confidential」", code: "not_confirmed" }) });
    renderApp("/upload");
    await screen.findByRole("heading", { name: "上傳" });
    const user = await fillForm();
    await user.click(confirmBox());
    await user.click(submitButton());
    await waitFor(() => expect(alertText()).toContain("請勾選「確認不是 Confidential」"));
  });

  it("U-01 an upload that gets no answer for 120 s fails as a lost connection, shown on screen", async () => {
    const aborted = vi.fn();
    setup({
      "POST /api/uploads": (_url, init) =>
        new Promise<Response>((_resolve, reject) =>
          init.signal?.addEventListener("abort", () => {
            aborted();
            reject(init.signal?.reason ?? new DOMException("aborted", "AbortError"));
          }),
        ),
    });
    renderApp("/upload");
    await screen.findByRole("heading", { name: "上傳" });
    const user = await fillForm();
    await user.click(confirmBox());

    vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout", "setInterval", "clearInterval"] });
    fireEvent.click(submitButton());
    await act(async () => {
      await vi.advanceTimersByTimeAsync(119_000);
    });
    expect(aborted).not.toHaveBeenCalled();
    expect(alertText()).toBe("");
    await act(async () => {
      await vi.advanceTimersByTimeAsync(1_500);
    });
    expect(aborted).toHaveBeenCalled();
    expect(alertText()).toMatch(/伺服器太久沒有回應|連不到後端/);
    expect(errorSpy).toHaveBeenCalled();
  });
});

describe("UploadPage recent uploads (U-34)", () => {
  it("U-34 each upload shows title, time and status; failed shows the reason; only 完成 links to the report", async () => {
    setup({}, [
      uploadRow(5, { title: "處理中的報告", upload_status: "processing" }),
      uploadRow(6, { title: "完成的報告", upload_status: "done", uploaded_at: "2026-12-04T10:00:00Z" }),
      uploadRow(7, { title: "失敗的報告", upload_status: "failed", upload_error: "摘要失敗：AI 回了錯誤" }),
    ]);
    renderApp("/upload");
    const rows = await screen.findAllByTestId("upload-row");
    expect(rows).toHaveLength(3);
    expect(screen.getByRole("heading", { name: "最近上傳" })).toBeInTheDocument();

    expect(rows[0]).toHaveTextContent("處理中的報告");
    expect(rows[0]).toHaveTextContent("處理中");
    expect(rows[0]).toHaveTextContent(formatDateTime("2026-12-05T03:04:05Z"));
    expect(within(rows[0]).queryByRole("link")).toBeNull();

    expect(rows[1]).toHaveTextContent("完成");
    expect(rows[1]).toHaveTextContent(formatDateTime("2026-12-04T10:00:00Z"));
    expect(within(rows[1]).getByRole("link", { name: "完成的報告" })).toHaveAttribute("href", "/reports/6");

    expect(rows[2]).toHaveTextContent("失敗");
    expect(rows[2]).toHaveTextContent("摘要失敗：AI 回了錯誤");
    expect(within(rows[2]).queryByRole("link")).toBeNull();
  });

  it("U-34 an empty list says so instead of showing nothing", async () => {
    setup();
    renderApp("/upload");
    expect(await screen.findByText(/還沒有上傳/)).toBeInTheDocument();
    expect(screen.queryAllByTestId("upload-row")).toHaveLength(0);
  });

  it("U-34 a list that cannot be loaded shows the error and logs it", async () => {
    setup({ "GET /api/uploads": () => json(500, { detail: "資料庫忙碌中" }) });
    renderApp("/upload");
    await waitFor(() => expect(alertText()).toContain("資料庫忙碌中"));
    expect(errorSpy).toHaveBeenCalled();
  });

  /** Fake timers around the whole app: let pending promises and timers run. */
  const tick = (ms: number) =>
    act(async () => {
      await vi.advanceTimersByTimeAsync(ms);
    });
  const listCalls = (calls: FakeCall[]) => calls.filter((c) => c.method === "GET" && c.url.pathname === "/api/uploads").length;

  it("U-34 while something is 處理中 the list reloads every 5 s, and stops when nothing is processing", async () => {
    vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout", "setInterval", "clearInterval"] });
    let answers = 0;
    const calls = setup({
      "GET /api/uploads": () => {
        answers += 1;
        return json(200, { items: [uploadRow(5, { title: "慢慢處理的報告", upload_status: answers >= 3 ? "done" : "processing" })] });
      },
    });
    renderApp("/upload");
    await tick(0);
    await tick(0);
    const start = listCalls(calls);
    expect(start).toBeGreaterThanOrEqual(1);
    expect(screen.getByTestId("upload-row")).toHaveTextContent("處理中");

    await tick(4_000);
    expect(listCalls(calls)).toBe(start); // not yet
    await tick(1_100);
    expect(listCalls(calls)).toBe(start + 1);
    await tick(5_000);
    expect(listCalls(calls)).toBe(start + 2);
    expect(screen.getByTestId("upload-row")).toHaveTextContent("完成");
    expect(within(screen.getByTestId("upload-row")).getByRole("link", { name: "慢慢處理的報告" })).toHaveAttribute("href", "/reports/5");

    await tick(30_000);
    expect(listCalls(calls)).toBe(start + 2); // nothing is processing any more: no more polling
  });

  it("U-34 with nothing 處理中 from the start there is no polling", async () => {
    vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout", "setInterval", "clearInterval"] });
    const calls = setup({}, [uploadRow(6, { title: "完成的報告" })]);
    renderApp("/upload");
    await tick(0);
    await tick(0);
    const start = listCalls(calls);
    expect(start).toBeGreaterThanOrEqual(1);
    await tick(30_000);
    expect(listCalls(calls)).toBe(start);
  });

  it("U-34 a failed reload while polling is shown on screen and logged (never silent)", async () => {
    vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout", "setInterval", "clearInterval"] });
    let n = 0;
    setup({
      "GET /api/uploads": () => {
        n += 1;
        if (n === 1) return json(200, { items: [uploadRow(5, { upload_status: "processing" })] });
        return json(500, { detail: "資料庫忙碌中" });
      },
    });
    renderApp("/upload");
    await tick(0);
    await tick(0);
    await tick(5_100);
    expect(alertText()).toContain("資料庫忙碌中");
    expect(errorSpy).toHaveBeenCalled();
  });
});

// ---------- motion.feature ----------
describe("UploadPage motion", () => {
  const toastTexts = () => screen.queryAllByTestId("toast").map((el) => el.textContent);

  it("M-10 an accepted upload: a check by the button and the toast 已上傳，開始處理", async () => {
    setup({ "POST /api/uploads": () => json(202, { id: 31, upload_status: "processing" }) });
    renderApp("/upload");
    await screen.findByRole("heading", { name: "上傳" });
    const user = await fillForm();
    await user.click(confirmBox());
    await user.click(submitButton());
    await waitFor(() => expect(toastTexts()).toEqual(["已上傳，開始處理"]));
    expect(screen.getByTestId("saved-tick")).toBeInTheDocument();
  });

  it("M-06 a refused upload (409) has no toast", async () => {
    setup({ "POST /api/uploads": () => json(409, { detail: "這份檔案已經上傳過（#120）", code: "duplicate", report_id: 120 }) });
    renderApp("/upload");
    await screen.findByRole("heading", { name: "上傳" });
    const user = await fillForm();
    await user.click(confirmBox());
    await user.click(submitButton());
    await waitFor(() => expect(alertText()).toContain("這份檔案已經上傳過"));
    expect(toastTexts()).toEqual([]);
  });
});
