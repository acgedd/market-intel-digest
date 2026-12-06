import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { en } from "./i18n/en";
import { zh } from "./i18n/zh";
import { LanguageProvider, storeLang } from "./i18n";
import { MAX_TOASTS, TOAST_MS } from "./motion";
import { addSuccess, TOAST_KINDS, toastKeys, ToastProvider, useToasts, type Toast, type ToastKind } from "./toasts";
import { TOAST, TOAST_VIEWPORT } from "./ui";

afterEach(() => {
  vi.useRealTimers();
});

/** Buttons that report one success of a kind each. */
function Probe() {
  const toasts = useToasts();
  return (
    <>
      {(["adopt", "classify", "reject", "undecided"] as ToastKind[]).map((kind) => (
        <button key={kind} type="button" onClick={() => toasts.success(kind)}>
          {kind}
        </button>
      ))}
      <button type="button" onClick={() => toasts.success("export", { count: 7 })}>
        export
      </button>
    </>
  );
}

function renderToasts() {
  return render(
    <LanguageProvider>
      <ToastProvider>
        <Probe />
      </ToastProvider>
    </LanguageProvider>,
  );
}

const texts = () => screen.queryAllByTestId("toast").map((el) => el.textContent);
const press = (name: string) => fireEvent.click(screen.getByRole("button", { name }));

describe("success toasts", () => {
  it("M-01 one success shows one toast with its text, in a polite live region that is not a status line", () => {
    renderToasts();
    press("adopt");
    expect(texts()).toEqual(["已採用"]);
    const region = screen.getByRole("region", { name: "通知" });
    expect(region).toHaveAttribute("aria-live", "polite");
    expect(region.querySelector('[role="status"]')).toBeNull();
  });

  it("M-02 the same kind three times makes one toast that counts: 已採用 3 篇", () => {
    renderToasts();
    press("adopt");
    press("adopt");
    press("adopt");
    expect(texts()).toEqual(["已採用 3 篇"]);
  });

  it("M-02 merging keeps the card and restarts its time; a new kind is a new card", () => {
    const list: Toast[] = [];
    let id = 0;
    const next = () => ++id;
    const one = addSuccess(list, "adopt", undefined, next);
    const two = addSuccess(one, "adopt", undefined, next);
    expect(two).toEqual([{ id: 1, kind: "adopt", n: 2, params: undefined }]);
    const three = addSuccess(two, "classify", undefined, next);
    expect(three.map((t) => t.kind)).toEqual(["adopt", "classify"]);
  });

  it("M-03 a toast leaves 3 seconds after its last success; the pointer on it holds it; a click closes it", async () => {
    vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"], shouldAdvanceTime: true });
    renderToasts();
    press("adopt");
    act(() => vi.advanceTimersByTime(TOAST_MS - 500));
    press("adopt"); // starts the 3 s again
    act(() => vi.advanceTimersByTime(TOAST_MS - 500));
    expect(texts()).toEqual(["已採用 2 篇"]);
    act(() => vi.advanceTimersByTime(600));
    await waitFor(() => expect(texts()).toEqual([]));

    press("classify");
    const card = screen.getByTestId("toast");
    fireEvent.mouseEnter(card);
    act(() => vi.advanceTimersByTime(TOAST_MS * 3));
    expect(texts()).toEqual(["分類已儲存"]);
    fireEvent.mouseLeave(card);
    act(() => vi.advanceTimersByTime(TOAST_MS - 100));
    expect(texts()).toEqual(["分類已儲存"]);
    act(() => vi.advanceTimersByTime(200));
    await waitFor(() => expect(texts()).toEqual([]));

    press("reject");
    fireEvent.click(screen.getByTestId("toast"));
    await waitFor(() => expect(texts()).toEqual([]));
  });

  it("M-04 different kinds each have a card, at most 3 at once, the oldest leaves first", async () => {
    renderToasts();
    press("adopt");
    press("classify");
    press("reject");
    press("undecided");
    await waitFor(() => expect(texts()).toEqual(["分類已儲存", "已設為不採用", "已改回未決定"]));
    expect(MAX_TOASTS).toBe(3);
  });

  it("M-07 a count passed with the success is in the text", () => {
    renderToasts();
    press("export");
    expect(texts()).toEqual(["已匯出 7 篇"]);
  });

  it("M-14 in English the texts are English, merged ones too: Adopted: 2 reports", () => {
    storeLang("en");
    renderToasts();
    press("adopt");
    press("adopt");
    expect(texts()).toEqual(["Adopted: 2 reports"]);
    expect(screen.getByRole("region", { name: "Notifications" })).toBeInTheDocument();
  });

  it("M-14 every kind has both texts in both catalogs, and the merged text takes {n} where it counts", () => {
    for (const kind of TOAST_KINDS) {
      const [one, many] = toastKeys(kind);
      expect(zh[one], one).toBeTruthy();
      expect(en[one], one).toBeTruthy();
      expect(zh[many], many).toBeTruthy();
      expect(en[many], many).toBeTruthy();
      expect(zh[many].includes("{n}"), many).toBe(en[many].includes("{n}"));
    }
  });

  it("M-13 the viewport is top centre on a phone and bottom right from 768px; cards take clicks, the strip does not", () => {
    expect(TOAST_VIEWPORT).toContain("top-16");
    expect(TOAST_VIEWPORT).toContain("inset-x-4");
    expect(TOAST_VIEWPORT).toContain("md:bottom-6");
    expect(TOAST_VIEWPORT).toContain("md:right-6");
    expect(TOAST_VIEWPORT).toContain("pointer-events-none");
    expect(TOAST).toContain("pointer-events-auto");
    // the house style: no colour of its own, no big shadow, no pill shape
    expect(TOAST).not.toMatch(/sage|sand|shadow-(lg|xl|2xl)|rounded-full/);
  });
});
