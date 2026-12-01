import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError } from "./api";
import { SAVE_TIMEOUT_MS, TIMEOUT_MESSAGE, withTimeout } from "./timeout";

beforeEach(() => {
  vi.useFakeTimers();
  vi.spyOn(console, "error").mockImplementation(() => {});
});
afterEach(() => {
  vi.useRealTimers();
});

describe("withTimeout", () => {
  it("exports the shared constants", () => {
    expect(SAVE_TIMEOUT_MS).toBe(30_000);
    expect(TIMEOUT_MESSAGE).toBe("伺服器太久沒有回應");
  });

  it("returns the answer and clears the timer when the request is fast", async () => {
    const result = await withTimeout(async () => "ok", 1000, "test");
    expect(result).toBe("ok");
    expect(vi.getTimerCount()).toBe(0);
  });

  it("aborts and fails as ApiError(0) on timeout, and logs it", async () => {
    let signal: AbortSignal | undefined;
    const p = withTimeout(
      (s) =>
        new Promise<string>((_resolve, reject) => {
          signal = s;
          s.addEventListener("abort", () => reject(new DOMException("aborted", "AbortError")));
        }),
      1000,
      "newsletter",
    );
    const caught = p.catch((e: unknown) => e);
    await vi.advanceTimersByTimeAsync(999);
    expect(signal?.aborted).toBe(false);
    await vi.advanceTimersByTimeAsync(1);
    const err = await caught;
    expect(signal?.aborted).toBe(true);
    expect(err).toBeInstanceOf(ApiError);
    expect((err as ApiError).status).toBe(0);
    expect((err as ApiError).message).toBe(TIMEOUT_MESSAGE);
    expect(console.error).toHaveBeenCalled();
  });

  it("passes other errors through unchanged", async () => {
    const boom = new ApiError(500, "boom");
    await expect(
      withTimeout(
        async () => {
          throw boom;
        },
        1000,
        "test",
      ),
    ).rejects.toBe(boom);
    expect(vi.getTimerCount()).toBe(0);
  });
});
