import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { LanguageProvider } from "../lib/i18n";
import { ToastProvider } from "../lib/toasts";
import type { Curation } from "../lib/types";
import { installFetch, json } from "../test/fakeFetch";
import { curation as makeCuration } from "../test/samples";
import { CurationControls } from "./CurationControls";

beforeEach(() => {
  vi.spyOn(console, "warn").mockImplementation(() => {});
  vi.spyOn(console, "error").mockImplementation(() => {});
});
afterEach(() => vi.unstubAllGlobals());

const result = (c: Curation) => json(200, { curation: c, changed: true, warnings: [] });

function renderControls(initial: Curation) {
  return render(
    <LanguageProvider>
      <ToastProvider>
        <CurationControls reportId={1} curation={initial} reportStatus="summarized" />
      </ToastProvider>
    </LanguageProvider>,
  );
}

const toastTexts = () => screen.queryAllByTestId("toast").map((el) => el.textContent);
const decisionRow = () => screen.getByRole("group", { name: "決定" }).parentElement as HTMLElement;

describe("CurationControls motion", () => {
  it.each([
    ["採用", "adopted", "已採用"],
    ["不採用", "rejected", "已設為不採用"],
  ] as const)("M-01 %s: a check next to the decision buttons and the toast %s", async (label, decision, text) => {
    installFetch({ "PUT /api/reports/1/decision": () => result(makeCuration(1, { decision })) });
    renderControls(makeCuration(1));
    expect(screen.queryByTestId("saved-tick")).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: label }));
    await waitFor(() => expect(toastTexts()).toEqual([text]));
    expect(within(decisionRow()).getByTestId("saved-tick")).toBeInTheDocument();
  });

  it("M-01 back to 未決定: the toast 已改回未決定", async () => {
    installFetch({ "PUT /api/reports/1/decision": () => result(makeCuration(1, { decision: "undecided" })) });
    renderControls(makeCuration(1, { decision: "adopted" }));
    await userEvent.click(screen.getByRole("button", { name: "未決定" }));
    await waitFor(() => expect(toastTexts()).toEqual(["已改回未決定"]));
  });

  it("M-05 a classification change: a check next to the selects (not the buttons) and 分類已儲存", async () => {
    installFetch({
      "PUT /api/reports/1/classification": () =>
        result(makeCuration(1, { library: { value: "Internal Insight", auto: "Public source", user: "Internal Insight" } })),
    });
    renderControls(makeCuration(1));
    const library = screen.getByRole("combobox", { name: "文件庫" });
    await userEvent.selectOptions(library, "Internal Insight");
    await waitFor(() => expect(toastTexts()).toEqual(["分類已儲存"]));
    expect(within(decisionRow()).queryByTestId("saved-tick")).toBeNull();
    const selectsRow = library.closest("div.flex") as HTMLElement;
    expect(within(selectsRow).getByTestId("saved-tick")).toBeInTheDocument();
  });

  it("M-06 a failed save (503) shows its alert and no toast, no check", async () => {
    installFetch({ "PUT /api/reports/1/decision": () => json(503, { detail: "busy" }) });
    renderControls(makeCuration(1));
    await userEvent.click(screen.getByRole("button", { name: "採用" }));
    await screen.findByRole("alert");
    expect(toastTexts()).toEqual([]);
    expect(screen.queryByTestId("saved-tick")).toBeNull();
  });
});

describe("CurationControls motion: late and lost answers", () => {
  function pending() {
    let release: (r: Response) => void = () => {};
    const promise = new Promise<Response>((resolve) => (release = resolve));
    return { promise: () => promise, release: (r: Response) => release(r) };
  }
  const wrap = (child: React.ReactNode) => (
    <LanguageProvider>
      <ToastProvider>{child}</ToastProvider>
    </LanguageProvider>
  );
  const controls = <CurationControls reportId={1} curation={makeCuration(1)} reportStatus="summarized" />;

  it("M-01 a save that ends after the row was left still shows its toast", async () => {
    const put = pending();
    installFetch({ "PUT /api/reports/1/decision": put.promise });
    const { rerender } = render(wrap(controls));
    await userEvent.click(screen.getByRole("button", { name: "採用" }));
    rerender(wrap(<div />)); // the row is gone
    put.release(result(makeCuration(1, { decision: "adopted" })));
    await waitFor(() => expect(toastTexts()).toEqual(["已採用"]));
  });

  it("M-01 a lost answer, then the check finds the change saved: the toast and the check", async () => {
    installFetch({
      "PUT /api/reports/1/decision": () => {
        throw new TypeError("down");
      },
      "GET /api/reports/1/curation": () => json(200, { curation: makeCuration(1, { decision: "adopted" }), history: [] }),
    });
    render(wrap(controls));
    await userEvent.click(screen.getByRole("button", { name: "採用" }));
    await waitFor(() => expect(toastTexts()).toEqual(["已採用"]));
    expect(within(decisionRow()).getByTestId("saved-tick")).toBeInTheDocument();
  });

  it("M-06 a lost answer, then the check finds a different change (another tab): no toast for this save", async () => {
    installFetch({
      "PUT /api/reports/1/decision": () => {
        throw new TypeError("down");
      },
      "GET /api/reports/1/curation": () => json(200, { curation: makeCuration(1, { decision: "rejected" }), history: [] }),
    });
    render(wrap(controls));
    await userEvent.click(screen.getByRole("button", { name: "採用" }));
    await waitFor(() => expect(screen.getByRole("button", { name: "不採用" })).toHaveAttribute("aria-pressed", "true"));
    expect(toastTexts()).toEqual([]);
    expect(screen.queryByTestId("saved-tick")).toBeNull();
  });
});
