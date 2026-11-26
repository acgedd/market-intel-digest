import { afterEach, describe, expect, it, vi } from "vitest";
import { installFetch, json, noContent } from "../test/fakeFetch";
import { ApiError, BUSY, NETWORK_ERROR, apiFetch, setUnauthorizedHandler } from "./api";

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

describe("apiFetch", () => {
  it("returns JSON and sends same-origin requests", async () => {
    const calls = installFetch({ "GET /api/health": () => json(200, { ok: true }) });
    await expect(apiFetch("/api/health")).resolves.toEqual({ ok: true });
    expect(calls[0].init.credentials).toBe("same-origin");
  });

  it("sends JSON bodies with Content-Type application/json and accepts 204", async () => {
    const calls = installFetch({ "POST /api/auth/logout": () => noContent() });
    await expect(apiFetch("/api/auth/logout", { json: {} })).resolves.toBeUndefined();
    expect(calls[0].method).toBe("POST");
    expect(new Headers(calls[0].init.headers).get("content-type")).toBe("application/json");
    expect(calls[0].init.body).toBe("{}");
  });

  it("401 calls the unauthorized handler (except the login call itself)", async () => {
    vi.spyOn(console, "warn").mockImplementation(() => {});
    const handler = vi.fn();
    setUnauthorizedHandler(handler);
    installFetch({
      "GET /api/reports": () => json(401, { detail: "請先登入" }),
      "POST /api/auth/login": () => json(401, { detail: "帳號或密碼錯誤" }),
    });
    expect((await failure(apiFetch("/api/reports"))).status).toBe(401);
    expect(handler).toHaveBeenCalledTimes(1);
    const login = await failure(apiFetch("/api/auth/login", { json: {}, skipAuthRedirect: true }));
    expect(login.message).toBe("帳號或密碼錯誤");
    expect(handler).toHaveBeenCalledTimes(1);
  });

  it("uses the backend detail for 422 and 429, a fixed text for 503", async () => {
    vi.spyOn(console, "warn").mockImplementation(() => {});
    vi.spyOn(console, "error").mockImplementation(() => {});
    installFetch({
      "GET /api/a": () => json(422, { detail: "參數錯誤：date_from 不能晚於 date_to" }),
      "GET /api/b": () => json(429, { detail: "登入失敗太多次，請 15 分鐘後再試" }),
      "GET /api/c": () => json(503, { detail: "anything" }),
    });
    expect((await failure(apiFetch("/api/a"))).message).toBe("參數錯誤：date_from 不能晚於 date_to");
    expect((await failure(apiFetch("/api/b"))).message).toBe("登入失敗太多次，請 15 分鐘後再試");
    expect((await failure(apiFetch("/api/c"))).message).toBe(BUSY);
  });

  it("a non-JSON error page shows a fixed message, never its content", async () => {
    const logged = vi.spyOn(console, "error").mockImplementation(() => {});
    installFetch({
      "GET /api/x": () =>
        new Response("<html>secret proxy page</html>", { status: 502, headers: { "content-type": "text/html" } }),
    });
    const err = await failure(apiFetch("/api/x"));
    expect(err.message).toBe("伺服器暫時沒有回應（HTTP 502），請確認後端已啟動");
    expect(err.message).not.toContain("secret");
    expect(logged).toHaveBeenCalled();
  });

  it("network failure gives the backend-not-running message and is logged", async () => {
    const logged = vi.spyOn(console, "error").mockImplementation(() => {});
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => {
        throw new TypeError("Failed to fetch");
      }),
    );
    const err = await failure(apiFetch("/api/health"));
    expect(err.status).toBe(0);
    expect(err.message).toBe(NETWORK_ERROR);
    expect(logged).toHaveBeenCalled();
  });
});
