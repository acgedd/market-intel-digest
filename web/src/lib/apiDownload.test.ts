import { afterEach, describe, expect, it, vi } from "vitest";
import { installFetch, json } from "../test/fakeFetch";
import {
  ApiError,
  BUSY,
  DEFAULT_DOWNLOAD_NAME,
  NETWORK_ERROR,
  REVOKE_DELAY_MS,
  apiDownload,
  safeFilename,
  saveBlob,
  setUnauthorizedHandler,
} from "./api";

afterEach(() => {
  setUnauthorizedHandler(null);
  vi.unstubAllGlobals();
});

async function failure(promise: Promise<unknown>): Promise<ApiError> {
  try {
    await promise;
  } catch (err) {
    if (err instanceof ApiError) return err;
    throw err;
  }
  throw new Error("expected a failure");
}

function zipResponse(headers: Record<string, string> = {}, status = 200): Response {
  return new Response("PK-fake-zip", {
    status,
    headers: { "content-type": "application/zip", ...headers },
  });
}

describe("apiDownload", () => {
  it("returns the file, the server's file name, the count and no warning", async () => {
    const calls = installFetch({
      "GET /api/curation/export": () =>
        zipResponse({
          "Content-Disposition": 'attachment; filename="mir-export-20261130-101500Z.zip"',
          "X-MIR-Export-Count": "7",
        }),
    });
    const result = await apiDownload("/api/curation/export");
    expect(await result.blob.text()).toBe("PK-fake-zip");
    expect(result.filename).toBe("mir-export-20261130-101500Z.zip");
    expect(result.count).toBe(7);
    expect(result.warning).toBeNull();
    expect(calls[0].method).toBe("GET");
    expect(calls[0].init.credentials).toBe("same-origin");
    expect(new Headers(calls[0].init.headers).get("accept")).toContain("application/zip");
  });

  it("passes on X-MIR-Warning", async () => {
    installFetch({
      "GET /api/curation/export": () =>
        zipResponse({
          "Content-Disposition": 'attachment; filename="a.zip"',
          "X-MIR-Export-Count": "2",
          "X-MIR-Warning": "activity-log-failed",
        }),
    });
    const result = await apiDownload("/api/curation/export");
    expect(result.warning).toBe("activity-log-failed");
    expect(result.count).toBe(2);
  });

  it("a missing or odd count header gives null; a missing file name gives the default", async () => {
    installFetch({
      "GET /api/a": () => zipResponse({ "X-MIR-Export-Count": "many" }),
      "GET /api/b": () => zipResponse({ "X-MIR-Export-Count": "-3" }),
      "GET /api/c": () => zipResponse(),
    });
    for (const path of ["/api/a", "/api/b", "/api/c"]) {
      const result = await apiDownload(path);
      expect(result.count).toBeNull();
      expect(result.filename).toBe(DEFAULT_DOWNLOAD_NAME);
    }
  });

  it("a hostile file name is cleaned: no path, no odd characters", async () => {
    installFetch({
      "GET /api/x": () => zipResponse({ "Content-Disposition": 'attachment; filename="..\\..\\evil/../x y.zip"' }),
    });
    expect((await apiDownload("/api/x")).filename).toBe("x_y.zip");
  });

  it("503 is BUSY, the backend's detail is used for 409 and 413, all are logged", async () => {
    const warned = vi.spyOn(console, "warn").mockImplementation(() => {});
    const errored = vi.spyOn(console, "error").mockImplementation(() => {});
    installFetch({
      "GET /api/e503": () => json(503, { detail: "ignored" }),
      "GET /api/e409": () => json(409, { detail: "還沒有採用任何報告，沒有東西可以匯出" }),
      "GET /api/e413": () => json(413, { detail: "超過 1,000 篇" }),
    });
    const e503 = await failure(apiDownload("/api/e503"));
    expect(e503.status).toBe(503);
    expect(e503.message).toBe(BUSY);
    expect((await failure(apiDownload("/api/e409"))).message).toBe("還沒有採用任何報告，沒有東西可以匯出");
    expect((await failure(apiDownload("/api/e413"))).message).toBe("超過 1,000 篇");
    expect(warned).toHaveBeenCalledTimes(2); // 409 and 413
    expect(errored).toHaveBeenCalledTimes(1); // 503
  });

  it("401 calls the unauthorized handler unless skipAuthRedirect", async () => {
    vi.spyOn(console, "warn").mockImplementation(() => {});
    const handler = vi.fn();
    setUnauthorizedHandler(handler);
    installFetch({ "GET /api/curation/export": () => json(401, { detail: "請先登入" }) });
    expect((await failure(apiDownload("/api/curation/export"))).status).toBe(401);
    expect(handler).toHaveBeenCalledTimes(1);
    await failure(apiDownload("/api/curation/export", { skipAuthRedirect: true }));
    expect(handler).toHaveBeenCalledTimes(1);
  });

  it("a non-JSON error page shows a fixed message, never its content", async () => {
    vi.spyOn(console, "error").mockImplementation(() => {});
    installFetch({
      "GET /api/x": () =>
        new Response("<html>secret proxy page</html>", { status: 502, headers: { "content-type": "text/html" } }),
    });
    const err = await failure(apiDownload("/api/x"));
    expect(err.message).toBe("伺服器暫時沒有回應（HTTP 502），請確認後端已啟動");
    expect(err.message).not.toContain("secret");
  });

  it("network failure gives the backend-not-running message and is logged", async () => {
    const logged = vi.spyOn(console, "error").mockImplementation(() => {});
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => {
        throw new TypeError("Failed to fetch");
      }),
    );
    const err = await failure(apiDownload("/api/curation/export"));
    expect(err.status).toBe(0);
    expect(err.message).toBe(NETWORK_ERROR);
    expect(logged).toHaveBeenCalled();
  });

  it("an abort is passed on as an abort, not as an ApiError", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => {
        throw new DOMException("aborted", "AbortError");
      }),
    );
    await expect(apiDownload("/api/curation/export")).rejects.toMatchObject({ name: "AbortError" });
  });

  it("a 200 that is not a zip (for example JSON or HTML from a proxy) is an error, logged", async () => {
    const logged = vi.spyOn(console, "error").mockImplementation(() => {});
    installFetch({ "GET /api/curation/export": () => json(200, { ok: true }) });
    const err = await failure(apiDownload("/api/curation/export"));
    expect(err.message).toBe("伺服器回應格式不對（HTTP 200）");
    expect(logged).toHaveBeenCalled();
  });

  it("a download that breaks while the body is read is a network error", async () => {
    const logged = vi.spyOn(console, "error").mockImplementation(() => {});
    const broken = zipResponse();
    vi.spyOn(broken, "blob").mockRejectedValue(new TypeError("network"));
    installFetch({ "GET /api/curation/export": () => broken });
    const err = await failure(apiDownload("/api/curation/export"));
    expect(err.message).toBe(NETWORK_ERROR);
    expect(logged).toHaveBeenCalled();
  });
});

describe("safeFilename", () => {
  it("takes the quoted or the plain name", () => {
    expect(safeFilename('attachment; filename="mir-export-20261130-101500Z.zip"')).toBe(
      "mir-export-20261130-101500Z.zip",
    );
    expect(safeFilename("attachment; filename=report.zip")).toBe("report.zip");
    expect(safeFilename("attachment; filename=report.ZIP; size=3")).toBe("report.ZIP");
  });

  it("prefers filename* and decodes it, then cleans it; a bad escape gives the default", () => {
    expect(safeFilename("attachment; filename=\"x.zip\"; filename*=UTF-8''mir%20export.zip")).toBe("mir_export.zip");
    expect(safeFilename("attachment; filename*=UTF-8''%E0%A4%A.zip")).toBe(DEFAULT_DOWNLOAD_NAME);
  });

  it("falls back to mir-export.zip for anything unusable", () => {
    expect(safeFilename(null)).toBe(DEFAULT_DOWNLOAD_NAME);
    expect(safeFilename("")).toBe(DEFAULT_DOWNLOAD_NAME);
    expect(safeFilename("attachment")).toBe(DEFAULT_DOWNLOAD_NAME);
    expect(safeFilename('attachment; filename=""')).toBe(DEFAULT_DOWNLOAD_NAME);
    expect(safeFilename('attachment; filename="report.pdf"')).toBe(DEFAULT_DOWNLOAD_NAME);
    expect(safeFilename('attachment; filename="..zip"')).toBe(DEFAULT_DOWNLOAD_NAME);
    expect(safeFilename(`attachment; filename="${"a".repeat(120)}.zip"`)).toBe(DEFAULT_DOWNLOAD_NAME);
  });

  it("removes path separators and leading dots, and replaces odd characters", () => {
    expect(safeFilename('attachment; filename="../../etc/passwd.zip"')).toBe("passwd.zip");
    expect(safeFilename('attachment; filename="C:\\Users\\me\\a.zip"')).toBe("a.zip");
    expect(safeFilename('attachment; filename=".hidden.zip"')).toBe("hidden.zip");
    expect(safeFilename('attachment; filename="報告.zip"')).toBe("__.zip");
  });
});

describe("saveBlob", () => {
  afterEach(() => {
    vi.useRealTimers();
    vi.restoreAllMocks();
    Reflect.deleteProperty(URL, "createObjectURL"); // jsdom has none: the tests add and remove them
    Reflect.deleteProperty(URL, "revokeObjectURL");
  });

  function stubUrl() {
    const create = vi.fn(() => "blob:fake-url");
    const revoke = vi.fn();
    Object.assign(URL, { createObjectURL: create, revokeObjectURL: revoke });
    return { create, revoke };
  }

  it("clicks a temporary download link with the file name, then revokes the URL later", () => {
    vi.useFakeTimers();
    const { create, revoke } = stubUrl();
    const seen: { href: string; download: string; inBody: boolean }[] = [];
    vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(function (this: HTMLAnchorElement) {
      seen.push({ href: this.getAttribute("href") ?? "", download: this.download, inBody: document.body.contains(this) });
    });
    const blob = new Blob(["x"], { type: "application/zip" });
    saveBlob(blob, "mir-export-20261130-101500Z.zip");

    expect(create).toHaveBeenCalledWith(blob);
    expect(seen).toEqual([{ href: "blob:fake-url", download: "mir-export-20261130-101500Z.zip", inBody: true }]);
    expect(document.querySelector("a[download]")).toBeNull(); // the link is removed again
    expect(revoke).not.toHaveBeenCalled(); // not at once: Safari may still be saving
    vi.advanceTimersByTime(REVOKE_DELAY_MS);
    expect(revoke).toHaveBeenCalledWith("blob:fake-url");
  });

  it("cleans the file name and uses the default when nothing is left", () => {
    vi.useFakeTimers();
    stubUrl();
    const names: string[] = [];
    vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(function (this: HTMLAnchorElement) {
      names.push(this.download);
    });
    saveBlob(new Blob(["x"]), "../a b.zip");
    saveBlob(new Blob(["x"]), "...");
    expect(names).toEqual(["a_b.zip", DEFAULT_DOWNLOAD_NAME]);
  });

  it("still removes the link and revokes the URL when the click throws", () => {
    vi.useFakeTimers();
    const { revoke } = stubUrl();
    vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {
      throw new Error("blocked");
    });
    expect(() => saveBlob(new Blob(["x"]), "a.zip")).toThrow("blocked");
    expect(document.querySelector("a[download]")).toBeNull();
    vi.advanceTimersByTime(REVOKE_DELAY_MS);
    expect(revoke).toHaveBeenCalledTimes(1);
  });
});
