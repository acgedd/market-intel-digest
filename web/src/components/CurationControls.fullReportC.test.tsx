import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ComponentProps } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { LanguageProvider } from "../lib/i18n";
import { ToastProvider } from "../lib/toasts";
import type { Curation } from "../lib/types";
import { SEG_ON } from "../lib/ui";
import { installFetch, json, type FakeCall, type FakeHandler } from "../test/fakeFetch";
import { TEXT_EN, TEXT_ZH, fgCuration } from "../test/fullReportCSamples";
import { field, frCuration, typed } from "../test/fullReportSamples";
import { CJK } from "../test/i18nContract";
import { CurationControls, SAVE_TIMEOUT_MS, TIMEOUT_MESSAGE } from "./CurationControls";

/**
 * full_report.feature part C, the 不下載 button of the controls (FG-09; FG-05 for a manual access).
 *   data-testid="skip-download-toggle", text 不下載 / Skip download.
 *   Shown only when the effective type is Full Report, the effective access is 需提供個人資料 and the report has no
 *   saved PDF. The controls learn the last part from the new prop `hasPdf` (default false).
 *   Pressed (`aria-pressed="true"`, the solid SEG_ON style) when `curation.skip_download` is true.
 *   A click saves `{skip_download: true | false}` with PUT /api/reports/<id>/classification and behaves like the
 *   other controls: the screen changes after the server answered, a tick and one toast on success, the error and
 *   the old state on a failure.
 */

beforeEach(() => {
  vi.spyOn(console, "warn").mockImplementation(() => {});
  vi.spyOn(console, "error").mockImplementation(() => {});
});
afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

type Props = ComponentProps<typeof CurationControls>;
const PUT = "PUT /api/reports/1/classification";
const GET_CURATION = "GET /api/reports/1/curation";

function renderControls(initial: Curation, extra: Record<string, unknown> = {}) {
  const props = { reportId: 1, curation: initial, reportStatus: "summarized", ...extra } as unknown as Props;
  return render(
    <LanguageProvider>
      <ToastProvider>
        <CurationControls {...props} />
      </ToastProvider>
    </LanguageProvider>,
  );
}

const result = (c: Curation) => json(200, { curation: c, changed: true, warnings: [] });
const toggle = () => screen.getByTestId("skip-download-toggle");
const noToggle = () => screen.queryByTestId("skip-download-toggle");
const toastTexts = () => screen.queryAllByTestId("toast").map((el) => el.textContent);
const putBodies = (calls: FakeCall[]) => calls.filter((c) => c.method === "PUT").map((c) => JSON.parse(String(c.init.body)));
const classes = (group: string) => group.split(" ");

/** A request that never answers; when aborted it rejects like a browser does. */
const hangs: FakeHandler = (_url, init) =>
  new Promise<Response>((_resolve, reject) =>
    init.signal?.addEventListener("abort", () => reject(init.signal?.reason ?? new DOMException("aborted", "AbortError"))),
  );

describe("CurationControls: when the 不下載 button is shown", () => {
  it("FG-09 a Full Report that asks for personal data and has no PDF has the button, not pressed", () => {
    renderControls(fgCuration(1));
    expect(toggle().tagName).toBe("BUTTON");
    expect(toggle()).toHaveAttribute("type", "button");
    expect(toggle()).toHaveTextContent(new RegExp(`^${TEXT_ZH.skipToggle}$`));
    expect(toggle()).toHaveAttribute("aria-pressed", "false");
    expect(toggle()).not.toHaveClass(...classes(SEG_ON));
  });

  it("FG-09 a state without skip_download (an older server) counts as not set", () => {
    renderControls(fgCuration(1, undefined));
    expect(toggle()).toHaveAttribute("aria-pressed", "false");
  });

  it("FG-09 a report marked 不下載 shows the button pressed, in the solid style", () => {
    renderControls(fgCuration(1, true));
    expect(toggle()).toHaveAttribute("aria-pressed", "true");
    expect(toggle()).toHaveClass(...classes(SEG_ON));
  });

  it("FG-09 the compact controls of a card have the button too", () => {
    renderControls(fgCuration(1), { compact: true });
    expect(toggle()).toHaveTextContent(TEXT_ZH.skipToggle);
  });

  it.each(["free", "paid", "failed", "unknown"])("FG-09 a Full Report whose access is %s has no button", (access) => {
    renderControls(fgCuration(1, false, access));
    expect(noToggle()).toBeNull();
  });

  it.each(["news", "short_article", null] as const)("FG-09 a report whose type is %s has no button", (kind) => {
    renderControls({ ...typed(1, kind), skip_download: false } as unknown as Curation);
    expect(noToggle()).toBeNull();
  });

  it("FG-09 a stored access of a report that is not a Full Report any more does not bring the button", () => {
    const state = frCuration(1, { content_type: field("news", "full_report", "news"), report_access: field(null, null, "form_required") });
    renderControls({ ...state, skip_download: false } as unknown as Curation);
    expect(noToggle()).toBeNull();
  });

  it("FG-09 a report that already has a saved PDF has no button (nothing is left to download)", () => {
    renderControls(fgCuration(1), { hasPdf: true });
    expect(noToggle()).toBeNull();
  });

  it("FG-09 hasPdf={false} is the same as leaving the prop out", () => {
    renderControls(fgCuration(1), { hasPdf: false });
    expect(toggle()).toBeInTheDocument();
  });

  it("FG-05 changing the access by hand to 需提供個人資料 brings the button", async () => {
    const calls = installFetch({
      [PUT]: () => result({ ...fgCuration(1), report_access: field("form_required", null, "form_required") } as unknown as Curation),
    });
    renderControls({ ...typed(1, "full_report"), skip_download: false } as unknown as Curation);
    expect(noToggle()).toBeNull();
    await userEvent.selectOptions(screen.getByRole("combobox", { name: "取得方式" }), "form_required");
    expect(await screen.findByTestId("skip-download-toggle")).toHaveAttribute("aria-pressed", "false");
    expect(putBodies(calls)).toEqual([{ report_access: "form_required" }]);
  });

  it("FG-05 changing the access away from 需提供個人資料 takes the button away", async () => {
    installFetch({ [PUT]: () => result(fgCuration(1, false, "paid")) });
    renderControls(fgCuration(1));
    expect(toggle()).toBeInTheDocument();
    await userEvent.selectOptions(screen.getByRole("combobox", { name: "取得方式" }), "paid");
    await waitFor(() => expect(noToggle()).toBeNull());
  });
});

describe("CurationControls: marking 不下載", () => {
  it("FG-09 a click saves {skip_download: true}, then shows the button pressed, the tick and one toast", async () => {
    const calls = installFetch({ [PUT]: () => result(fgCuration(1, true)) });
    const onSaved = vi.fn();
    renderControls(fgCuration(1), { onSaved });
    expect(screen.queryByTestId("saved-tick")).toBeNull();
    await userEvent.click(toggle());
    await waitFor(() => expect(toggle()).toHaveAttribute("aria-pressed", "true"));
    expect(putBodies(calls)).toEqual([{ skip_download: true }]);
    const put = calls.find((c) => c.method === "PUT")!;
    expect(put.url.pathname).toBe("/api/reports/1/classification");
    expect(new Headers(put.init.headers).get("X-MIR-Request")).toBe("1");
    expect(toggle()).toHaveClass(...classes(SEG_ON));
    expect(screen.getByTestId("saved-tick")).toBeInTheDocument();
    await waitFor(() => expect(toastTexts()).toHaveLength(1));
    expect(toastTexts()[0]).toBeTruthy();
    expect(screen.queryByRole("alert")).toBeNull();
    expect(onSaved).toHaveBeenCalledTimes(1);
    expect((onSaved.mock.calls[0][0] as { skip_download?: boolean }).skip_download).toBe(true);
  });

  it("FG-09 a second click takes it back: {skip_download: false}, the button is not pressed any more", async () => {
    const calls = installFetch({ [PUT]: () => result(fgCuration(1, false)) });
    renderControls(fgCuration(1, true));
    await userEvent.click(toggle());
    await waitFor(() => expect(toggle()).toHaveAttribute("aria-pressed", "false"));
    expect(putBodies(calls)).toEqual([{ skip_download: false }]);
    expect(toggle()).not.toHaveClass(...classes(SEG_ON));
    expect(screen.getByTestId("saved-tick")).toBeInTheDocument();
    await waitFor(() => expect(toastTexts()).toHaveLength(1));
  });

  it("FG-09 the value is a boolean, never null or a string", async () => {
    let state = false;
    const calls = installFetch({
      [PUT]: (_url, init) => {
        state = (JSON.parse(String(init.body)) as { skip_download: boolean }).skip_download;
        return result(fgCuration(1, state));
      },
    });
    renderControls(fgCuration(1));
    await userEvent.click(toggle());
    await waitFor(() => expect(toggle()).toHaveAttribute("aria-pressed", "true"));
    await userEvent.click(toggle());
    await waitFor(() => expect(toggle()).toHaveAttribute("aria-pressed", "false"));
    const bodies = putBodies(calls);
    expect(bodies).toEqual([{ skip_download: true }, { skip_download: false }]);
    for (const body of bodies) expect(typeof body.skip_download).toBe("boolean");
  });

  it("FG-09 the button changes only after the server answered and cannot be used meanwhile", async () => {
    let release: (r: Response) => void = () => {};
    const calls = installFetch({ [PUT]: () => new Promise<Response>((resolve) => (release = resolve)) });
    renderControls(fgCuration(1));
    await userEvent.click(toggle());
    expect(toggle()).toHaveAttribute("aria-pressed", "false");
    expect(toggle()).toHaveAttribute("aria-disabled", "true");
    await userEvent.click(toggle()); // ignored while saving
    expect(putBodies(calls)).toHaveLength(1);
    release(result(fgCuration(1, true)));
    await waitFor(() => expect(toggle()).toHaveAttribute("aria-pressed", "true"));
    expect(toggle().getAttribute("aria-disabled")).not.toBe("true");
  });
});

describe("CurationControls: a 不下載 save that fails", () => {
  it.each([
    [409, { detail: "後端說：不行" }, "後端說：不行"],
    [422, { detail: "skip_download 要是布林值", code: "request.invalid" }, "skip_download 要是布林值"],
    [503, { detail: "busy" }, null],
  ])("FG-09 a %s answer shows the error, leaves the button as it was, and gives no tick and no toast", async (status, body, shown) => {
    installFetch({ [PUT]: () => json(status, body) });
    const onSaved = vi.fn();
    renderControls(fgCuration(1), { onSaved });
    await userEvent.click(toggle());
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveClass("text-danger");
    expect(alert.textContent).toBeTruthy();
    if (shown) expect(alert).toHaveTextContent(shown);
    expect(toggle()).toHaveAttribute("aria-pressed", "false");
    expect(toggle().getAttribute("aria-disabled")).not.toBe("true");
    expect(screen.queryByTestId("saved-tick")).toBeNull();
    expect(toastTexts()).toEqual([]);
    expect(onSaved).not.toHaveBeenCalled();
    expect(console.error).toHaveBeenCalled();
  });

  it("FG-09 a failed take-back leaves the button pressed", async () => {
    installFetch({ [PUT]: () => json(409, { detail: "後端說：不行" }) });
    renderControls(fgCuration(1, true));
    await userEvent.click(toggle());
    expect(await screen.findByRole("alert")).toHaveTextContent("後端說：不行");
    expect(toggle()).toHaveAttribute("aria-pressed", "true");
    expect(toastTexts()).toEqual([]);
  });

  it("FG-09 a lost connection is shown; the server did not save, so the button stays as it was and there is no toast", async () => {
    installFetch({
      [PUT]: () => {
        throw new TypeError("network down");
      },
      [GET_CURATION]: () => json(200, { curation: fgCuration(1), history: [] }),
    });
    renderControls(fgCuration(1));
    await userEvent.click(toggle());
    expect(await screen.findByRole("alert")).toBeInTheDocument();
    expect(toggle()).toHaveAttribute("aria-pressed", "false");
    expect(screen.queryByTestId("saved-tick")).toBeNull();
    expect(toastTexts()).toEqual([]);
  });

  it("FG-09 a lost answer of a save the server did make: the check finds it, the button is pressed, tick and toast", async () => {
    installFetch({
      [PUT]: () => {
        throw new TypeError("network down");
      },
      [GET_CURATION]: () => json(200, { curation: { ...fgCuration(1, true), updated_at: "2026-12-16T03:04:05.123Z" }, history: [] }),
    });
    renderControls(fgCuration(1));
    await userEvent.click(toggle());
    await waitFor(() => expect(toggle()).toHaveAttribute("aria-pressed", "true"));
    expect(screen.getByTestId("saved-tick")).toBeInTheDocument();
    await waitFor(() => expect(toastTexts()).toHaveLength(1));
  });

  it("FG-09 a save that never answers times out: the error is shown, the button goes back, no tick and no toast", async () => {
    vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"], shouldAdvanceTime: true });
    const calls = installFetch({
      [PUT]: hangs,
      [GET_CURATION]: () => json(200, { curation: fgCuration(1), history: [] }),
    });
    renderControls(fgCuration(1));
    await userEvent.click(toggle());
    expect(toggle()).toHaveAttribute("aria-disabled", "true");
    await act(async () => {
      vi.advanceTimersByTime(SAVE_TIMEOUT_MS + 100);
    });
    expect(await screen.findByRole("alert")).toHaveTextContent(TIMEOUT_MESSAGE);
    await waitFor(() => expect(calls.some((c) => c.method === "GET" && c.url.pathname === "/api/reports/1/curation")).toBe(true));
    await waitFor(() => expect(toggle().getAttribute("aria-disabled")).not.toBe("true"));
    expect(toggle()).toHaveAttribute("aria-pressed", "false");
    expect(screen.queryByTestId("saved-tick")).toBeNull();
    expect(toastTexts()).toEqual([]);
  });
});

describe("CurationControls: English (part C)", () => {
  it("FG-25 the button says Skip download", () => {
    localStorage.setItem("mir.lang", "en");
    renderControls(fgCuration(1));
    expect(toggle()).toHaveTextContent(new RegExp(`^${TEXT_EN.skipToggle}$`));
    expect(toggle().textContent).not.toMatch(CJK);
    expect(toggle().getAttribute("title") ?? "").not.toMatch(CJK);
    expect(toggle().getAttribute("aria-label") ?? "").not.toMatch(CJK);
  });
});
