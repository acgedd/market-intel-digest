import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { installFetch, json, type FakeCall } from "../test/fakeFetch";
import { LanguageProvider } from "../lib/i18n";
import { ToastProvider } from "../lib/toasts";
import { ExportButton } from "./ExportButton";

const { saveBlob } = vi.hoisted(() => ({ saveBlob: vi.fn() }));
vi.mock("../lib/api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../lib/api")>()),
  saveBlob,
}));

let errorSpy: ReturnType<typeof vi.spyOn>;
beforeEach(() => {
  saveBlob.mockReset();
  vi.spyOn(console, "warn").mockImplementation(() => {});
  errorSpy = vi.spyOn(console, "error").mockImplementation(() => {});
});
afterEach(() => vi.unstubAllGlobals());

function zip(headers: Record<string, string> = {}): Response {
  return new Response("PK-fake-zip", {
    status: 200,
    headers: {
      "content-type": "application/zip",
      "Content-Disposition": 'attachment; filename="mir-export-20261130-101500Z.zip"',
      "X-MIR-Export-Count": "3",
      ...headers,
    },
  });
}

const exportCalls = (calls: FakeCall[]) => calls.filter((c) => c.url.pathname === "/api/curation/export");
const button = () => screen.getByRole("button", { name: /匯出/ });

describe("ExportButton", () => {
  it("shows the number of adopted reports and the note that filters do not matter", () => {
    render(<ExportButton adoptedTotal={3} />);
    expect(button()).toHaveTextContent("匯出已採用的 3 篇（zip）");
    expect(button()).toBeEnabled();
    expect(screen.getByText("匯出全部已採用的報告，不受篩選影響")).toBeInTheDocument();
    expect(screen.queryByText("還沒有採用任何報告")).toBeNull();
  });

  it("0 adopted: disabled, says why, and never calls the backend", async () => {
    const calls = installFetch({});
    render(<ExportButton adoptedTotal={0} />);
    expect(button()).toBeDisabled();
    expect(button()).toHaveTextContent("匯出已採用的 0 篇（zip）");
    expect(screen.getByText("還沒有採用任何報告")).toBeInTheDocument();
    await userEvent.click(button());
    expect(calls).toHaveLength(0);
  });

  it("number not known yet: disabled", () => {
    render(<ExportButton adoptedTotal={null} />);
    expect(button()).toBeDisabled();
    expect(button()).toHaveTextContent("匯出已採用的報告（zip）");
  });

  it("success: runs once while 匯出中…, saves the file under the server's name, says 已下載 N 篇", async () => {
    let finish: (r: Response) => void = () => {};
    const calls = installFetch({
      "GET /api/curation/export": () => new Promise<Response>((resolve) => (finish = resolve)),
    });
    render(<ExportButton adoptedTotal={3} />);
    await userEvent.click(button());
    expect(button()).toHaveTextContent("匯出中…");
    expect(button()).toBeDisabled();
    await userEvent.click(button()); // a second click does nothing
    finish(zip());
    expect(await screen.findByTestId("export-done")).toHaveTextContent("已下載 3 篇");
    expect(exportCalls(calls)).toHaveLength(1);
    expect(saveBlob).toHaveBeenCalledTimes(1);
    const [blob, name] = saveBlob.mock.calls[0] as [Blob, string];
    expect(await blob.text()).toBe("PK-fake-zip");
    expect(name).toBe("mir-export-20261130-101500Z.zip");
    expect(screen.queryByTestId("export-warning")).toBeNull();
    expect(screen.queryByTestId("export-error")).toBeNull();
    expect(button()).toHaveTextContent("匯出已採用的 3 篇（zip）");
    expect(button()).toBeEnabled();
  });

  it("a missing count header still says 已下載", async () => {
    installFetch({ "GET /api/curation/export": () => zip({ "X-MIR-Export-Count": "" }) });
    render(<ExportButton adoptedTotal={3} />);
    await userEvent.click(button());
    expect(await screen.findByTestId("export-done")).toHaveTextContent(/^已下載$/);
  });

  it("warning header: the file is saved and an orange line says the activity log failed", async () => {
    installFetch({ "GET /api/curation/export": () => zip({ "X-MIR-Warning": "activity-log-failed" }) });
    render(<ExportButton adoptedTotal={3} />);
    await userEvent.click(button());
    expect(await screen.findByTestId("export-done")).toHaveTextContent("已下載 3 篇");
    const warning = screen.getByTestId("export-warning");
    expect(warning).toHaveTextContent("檔案已下載，但動態紀錄沒有寫進去");
    expect(warning).toHaveClass("text-warn");
    expect(saveBlob).toHaveBeenCalledTimes(1);
  });

  it("an unknown warning header is still shown, not hidden", async () => {
    installFetch({ "GET /api/curation/export": () => zip({ "X-MIR-Warning": "something-new" }) });
    render(<ExportButton adoptedTotal={3} />);
    await userEvent.click(button());
    expect(await screen.findByTestId("export-warning")).toHaveTextContent("something-new");
  });

  it.each([
    [409, { detail: "目前沒有已採用的報告可以匯出" }, "目前沒有已採用的報告可以匯出"],
    [413, { detail: "已採用的報告超過 1,000 篇，無法一次匯出" }, "已採用的報告超過 1,000 篇，無法一次匯出"],
    [503, { detail: "系統忙碌" }, "系統忙碌，請稍後再試"],
    [401, { detail: "請先登入" }, "請先登入"],
  ])("HTTP %i: red text with the reason, nothing saved, console.error or warn", async (status, body, text) => {
    installFetch({ "GET /api/curation/export": () => json(status, body) });
    render(<ExportButton adoptedTotal={3} />);
    await userEvent.click(button());
    const alert = await screen.findByTestId("export-error");
    expect(alert).toHaveTextContent(text);
    expect(alert).toHaveClass("text-danger");
    expect(saveBlob).not.toHaveBeenCalled();
    expect(screen.queryByTestId("export-done")).toBeNull();
    expect(button()).toBeEnabled(); // can try again
    expect(errorSpy).toHaveBeenCalled(); // the component logs every failure
  });

  it("network error: red text, nothing saved", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => {
        throw new TypeError("failed to fetch");
      }),
    );
    render(<ExportButton adoptedTotal={3} />);
    await userEvent.click(button());
    expect(await screen.findByTestId("export-error")).toHaveTextContent("連不到後端，請確認後端已啟動");
    expect(saveBlob).not.toHaveBeenCalled();
  });

  it("saveBlob throwing: red text and console.error, no 已下載", async () => {
    saveBlob.mockImplementation(() => {
      throw new Error("blocked by the browser");
    });
    installFetch({ "GET /api/curation/export": () => zip() });
    render(<ExportButton adoptedTotal={3} />);
    await userEvent.click(button());
    expect(await screen.findByTestId("export-error")).toHaveTextContent("下載檔案失敗");
    expect(screen.queryByTestId("export-done")).toBeNull();
    expect(errorSpy).toHaveBeenCalledWith("[export]", expect.any(Error));
    await waitFor(() => expect(button()).toBeEnabled());
  });

  it("a new export clears the old message", async () => {
    let fail = true;
    installFetch({ "GET /api/curation/export": () => (fail ? json(409, { detail: "沒有可匯出的報告" }) : zip()) });
    render(<ExportButton adoptedTotal={3} />);
    await userEvent.click(button());
    expect(await screen.findByTestId("export-error")).toBeInTheDocument();
    fail = false;
    await userEvent.click(button());
    expect(await screen.findByTestId("export-done")).toBeInTheDocument();
    expect(screen.queryByTestId("export-error")).toBeNull();
  });
});

// ---------- motion.feature ----------
describe("ExportButton motion", () => {
  const renderWithToasts = () =>
    render(
      <LanguageProvider>
        <ToastProvider>
          <ExportButton adoptedTotal={3} />
        </ToastProvider>
      </LanguageProvider>,
    );
  const toastTexts = () => screen.queryAllByTestId("toast").map((el) => el.textContent);

  it("M-07 a finished export: a check by the button and the toast 已匯出 3 篇", async () => {
    installFetch({ "GET /api/curation/export": () => zip() });
    renderWithToasts();
    await userEvent.click(button());
    await screen.findByTestId("export-done");
    expect(toastTexts()).toEqual(["已匯出 3 篇"]);
    expect(screen.getByTestId("saved-tick")).toBeInTheDocument();
  });

  it("M-06 a failed export shows its error and no toast", async () => {
    installFetch({ "GET /api/curation/export": () => json(500, { detail: "壞了" }) });
    renderWithToasts();
    await userEvent.click(button());
    await screen.findByTestId("export-error");
    expect(toastTexts()).toEqual([]);
    expect(screen.queryByTestId("saved-tick")).toBeNull();
  });
});
