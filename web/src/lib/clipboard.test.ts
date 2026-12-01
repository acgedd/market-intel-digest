import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { copyRich } from "./clipboard";

class FakeClipboardItem {
  constructor(public readonly data: Record<string, Blob>) {}
}

beforeEach(() => {
  vi.spyOn(console, "error").mockImplementation(() => {});
});
afterEach(() => {
  vi.unstubAllGlobals();
});

function stubClipboard(clipboard: Partial<Clipboard> | undefined) {
  vi.stubGlobal("navigator", { clipboard });
}

describe("copyRich", () => {
  it("writes text/html and text/plain when ClipboardItem exists", async () => {
    const write = vi.fn().mockResolvedValue(undefined);
    const writeText = vi.fn();
    vi.stubGlobal("ClipboardItem", FakeClipboardItem);
    stubClipboard({ write, writeText });
    await expect(copyRich("<p>hi</p>", "hi")).resolves.toBe("rich");
    expect(write).toHaveBeenCalledTimes(1);
    const items = write.mock.calls[0][0] as FakeClipboardItem[];
    expect(Object.keys(items[0].data).sort()).toEqual(["text/html", "text/plain"]);
    expect(await items[0].data["text/html"].text()).toBe("<p>hi</p>");
    expect(await items[0].data["text/plain"].text()).toBe("hi");
    expect(writeText).not.toHaveBeenCalled();
  });

  it("falls back to plain text when ClipboardItem is missing", async () => {
    const writeText = vi.fn().mockResolvedValue(undefined);
    vi.stubGlobal("ClipboardItem", undefined);
    stubClipboard({ writeText });
    await expect(copyRich("<p>hi</p>", "hi")).resolves.toBe("plain");
    expect(writeText).toHaveBeenCalledWith("hi");
  });

  it("falls back to plain text when the rich write fails", async () => {
    const write = vi.fn().mockRejectedValue(new Error("denied"));
    const writeText = vi.fn().mockResolvedValue(undefined);
    vi.stubGlobal("ClipboardItem", FakeClipboardItem);
    stubClipboard({ write, writeText });
    await expect(copyRich("<p>hi</p>", "hi")).resolves.toBe("plain");
    expect(writeText).toHaveBeenCalledWith("hi");
    expect(console.error).toHaveBeenCalled();
  });

  it("throws when plain text fails too", async () => {
    const writeText = vi.fn().mockRejectedValue(new Error("denied"));
    vi.stubGlobal("ClipboardItem", undefined);
    stubClipboard({ writeText });
    await expect(copyRich("<p>hi</p>", "hi")).rejects.toThrow();
    expect(console.error).toHaveBeenCalled();
  });

  it("throws when there is no clipboard at all", async () => {
    vi.stubGlobal("ClipboardItem", undefined);
    stubClipboard(undefined);
    await expect(copyRich("<p>hi</p>", "hi")).rejects.toThrow();
  });
});
