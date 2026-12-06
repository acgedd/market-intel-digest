import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { installFetch, json, type FakeCall, type FakeHandler } from "../test/fakeFetch";
import { curation as makeCuration } from "../test/samples";
import type { Curation } from "../lib/types";
import { zh } from "../lib/i18n/zh";
import { CurationControls } from "./CurationControls";

// the texts moved into the catalog (i18n); the tests run in Chinese, as before
const BUSY_NOT_SAVED = zh["curate.busy_not_saved"];
const EXCLUDED_NOTE = zh["curate.excluded_note"];

beforeEach(() => {
  vi.spyOn(console, "warn").mockImplementation(() => {});
  vi.spyOn(console, "error").mockImplementation(() => {});
});
afterEach(() => vi.unstubAllGlobals());

function result(c: Curation, warnings: string[] = []) {
  return json(200, { curation: c, changed: true, warnings });
}

function Harness({
  id = 1,
  initial,
  status = "summarized",
  onSaved,
}: {
  id?: number;
  initial: Curation;
  status?: string;
  onSaved?: (c: Curation) => void;
}) {
  return <CurationControls reportId={id} curation={initial} reportStatus={status} onSaved={onSaved} />;
}

function bodyOf(call: FakeCall): unknown {
  return JSON.parse(String(call.init.body));
}

function putCalls(calls: FakeCall[]) {
  return calls.filter((c) => c.method === "PUT");
}

describe("CurationControls: decision", () => {
  it.each([
    ["採用", "adopted"],
    ["不採用", "rejected"],
  ] as const)("the %s button sends %s", async (label, decision) => {
    const calls = installFetch({
      "PUT /api/reports/1/decision": () => result(makeCuration(1, { decision })),
    });
    const saved = vi.fn();
    render(<Harness initial={makeCuration(1)} onSaved={saved} />);
    await userEvent.click(screen.getByRole("button", { name: label }));
    await waitFor(() => expect(screen.getByRole("button", { name: label })).toHaveAttribute("aria-pressed", "true"));
    expect(putCalls(calls)).toHaveLength(1);
    expect(bodyOf(putCalls(calls)[0])).toEqual({ decision });
    expect(new Headers(putCalls(calls)[0].init.headers).get("X-MIR-Request")).toBe("1");
    expect(saved).toHaveBeenCalledWith(expect.objectContaining({ decision }));
    expect(screen.getByRole("button", { name: "未決定" })).toHaveAttribute("aria-pressed", "false");
    // the pressed segment is the light one (SEG_ON); the others are not
    expect(screen.getByRole("button", { name: label })).toHaveClass("bg-fg");
    expect(screen.getByRole("button", { name: "未決定" })).not.toHaveClass("bg-fg");
  });

  it("the 未決定 button sends undecided from an adopted report", async () => {
    const calls = installFetch({
      "PUT /api/reports/1/decision": () => result(makeCuration(1, { decision: "undecided" })),
    });
    render(<Harness initial={makeCuration(1, { decision: "adopted" })} />);
    expect(screen.getByRole("button", { name: "採用" })).toHaveAttribute("aria-pressed", "true");
    await userEvent.click(screen.getByRole("button", { name: "未決定" }));
    await waitFor(() => expect(screen.getByRole("button", { name: "未決定" })).toHaveAttribute("aria-pressed", "true"));
    expect(bodyOf(putCalls(calls)[0])).toEqual({ decision: "undecided" });
  });

  it("clicking the value that is already set sends nothing", async () => {
    const calls = installFetch({});
    render(<Harness initial={makeCuration(1, { decision: "rejected" })} />);
    await userEvent.click(screen.getByRole("button", { name: "不採用" }));
    expect(putCalls(calls)).toHaveLength(0);
  });

  it("shows 儲存中… and disables the controls until the server answers", async () => {
    let release: (r: Response) => void = () => {};
    installFetch({
      "PUT /api/reports/1/decision": () => new Promise<Response>((resolve) => (release = resolve)),
    });
    render(<Harness initial={makeCuration(1)} />);
    await userEvent.click(screen.getByRole("button", { name: "採用" }));
    expect(await screen.findByText("儲存中…")).toBeInTheDocument();
    // aria-disabled, not disabled: the keyboard focus must stay where it is
    for (const name of ["採用", "不採用", "未決定"]) {
      expect(screen.getByRole("button", { name })).toHaveAttribute("aria-disabled", "true");
      expect(screen.getByRole("button", { name })).not.toBeDisabled();
    }
    expect(screen.getByRole("combobox", { name: "文件庫" })).toHaveAttribute("aria-disabled", "true");
    expect(screen.getByRole("combobox", { name: "子資料夾" })).toHaveAttribute("aria-disabled", "true");
    // the old value stays until the answer comes
    expect(screen.getByRole("button", { name: "採用" })).toHaveAttribute("aria-pressed", "false");
    release(result(makeCuration(1, { decision: "adopted" })));
    await waitFor(() => expect(screen.queryByText("儲存中…")).toBeNull());
    expect(screen.getByRole("button", { name: "採用" })).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByRole("button", { name: "採用" })).not.toHaveAttribute("aria-disabled");
  });

  it("while saving, clicks and changes are ignored, and the focus stays on the button", async () => {
    let release: (r: Response) => void = () => {};
    const calls = installFetch({
      "PUT /api/reports/1/decision": () => new Promise<Response>((resolve) => (release = resolve)),
    });
    render(<Harness initial={makeCuration(1)} />);
    const adopt = screen.getByRole("button", { name: "採用" });
    await userEvent.click(adopt);
    await screen.findByText("儲存中…");
    expect(adopt).toHaveFocus();
    await userEvent.click(screen.getByRole("button", { name: "不採用" }));
    await userEvent.selectOptions(screen.getByRole("combobox", { name: "子資料夾" }), "Technology");
    expect(putCalls(calls)).toHaveLength(1);
    expect(screen.getByRole("combobox", { name: "子資料夾" })).toHaveValue("auto");
    release(result(makeCuration(1, { decision: "adopted" })));
    await waitFor(() => expect(screen.queryByText("儲存中…")).toBeNull());
    expect(putCalls(calls)).toHaveLength(1);
  });

  it("the status area is always in the page (a live region), also when nothing is happening", () => {
    installFetch({});
    render(<Harness initial={makeCuration(1)} />);
    expect(screen.getByRole("status")).toBeInTheDocument();
    expect(screen.getByRole("status")).toBeEmptyDOMElement();
  });

  it("an excluded report cannot be adopted", async () => {
    const calls = installFetch({});
    render(<Harness initial={makeCuration(1)} status="excluded" />);
    const adopt = screen.getByRole("button", { name: "採用" });
    expect(adopt).toBeDisabled();
    expect(adopt).toHaveAttribute("title", EXCLUDED_NOTE);
    expect(screen.getByText(EXCLUDED_NOTE)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "不採用" })).toBeEnabled();
    await userEvent.click(adopt);
    expect(putCalls(calls)).toHaveLength(0);
  });
});

describe("CurationControls: classification", () => {
  it("lists 自動（auto value） and the choices; the library and category selects send only the changed field", async () => {
    const calls = installFetch({
      "PUT /api/reports/1/classification": (_url, init) => {
        const body = JSON.parse(String(init.body)) as Record<string, string | null>;
        return result(
          makeCuration(1, {
            library: { value: "Internal Insight", auto: "Public source", user: "Internal Insight" },
            category: { value: body.category ?? "Competitors", auto: "Competitors", user: body.category ?? null },
          }),
        );
      },
    });
    render(<Harness initial={makeCuration(1)} />);
    const library = screen.getByRole("combobox", { name: "文件庫" });
    const category = screen.getByRole("combobox", { name: "子資料夾" });
    expect(Array.from((library as HTMLSelectElement).options).map((o) => o.text)).toEqual([
      "自動（Public source）",
      "Public source",
      "Internal Insight",
    ]);
    expect(Array.from((category as HTMLSelectElement).options).map((o) => o.text)).toEqual([
      "自動（Competitors）",
      "Market Trend",
      "Competitors",
      "Technology",
      "Exhibition",
    ]);

    await userEvent.selectOptions(library, "Internal Insight");
    await waitFor(() => expect(library).toHaveValue("Internal Insight"));
    expect(bodyOf(putCalls(calls)[0])).toEqual({ library: "Internal Insight" });

    await userEvent.selectOptions(category, "Technology");
    await waitFor(() => expect(category).toHaveValue("Technology"));
    expect(bodyOf(putCalls(calls)[1])).toEqual({ category: "Technology" });
  });

  it("choosing 自動 sends null and the 人工 mark goes away", async () => {
    const calls = installFetch({
      "PUT /api/reports/1/classification": () => result(makeCuration(1)),
    });
    render(
      <Harness
        initial={makeCuration(1, {
          category: { value: "Technology", auto: "Competitors", user: "Technology" },
        })}
      />,
    );
    const mark = screen.getByText("人工");
    expect(mark).toHaveAttribute("title", "自動值：Competitors");
    const category = screen.getByRole("combobox", { name: "子資料夾" });
    expect(category).toHaveValue("Technology");
    await userEvent.selectOptions(category, "自動（Competitors）");
    await waitFor(() => expect(screen.queryByText("人工")).toBeNull());
    expect(bodyOf(putCalls(calls)[0])).toEqual({ category: null });
    expect(category).toHaveValue("auto");
  });

  it("an internal-only report has no Public source choice", () => {
    installFetch({});
    render(
      <Harness
        initial={makeCuration(1, {
          internal_only: true,
          library: { value: "Internal Insight", auto: "Internal Insight", user: null },
        })}
      />,
    );
    const library = screen.getByRole("combobox", { name: "文件庫" }) as HTMLSelectElement;
    expect(Array.from(library.options).map((o) => o.text)).toEqual(["自動（Internal Insight）", "Internal Insight"]);
    // the category select is unaffected
    expect((screen.getByRole("combobox", { name: "子資料夾" }) as HTMLSelectElement).options).toHaveLength(5);
  });

  it("an internal-only report with a stored Public source choice shows Internal Insight, never Public source", () => {
    installFetch({});
    render(
      <Harness
        initial={makeCuration(1, {
          internal_only: true,
          library: { value: "Internal Insight", auto: "Public source", user: "Public source" },
        })}
      />,
    );
    const library = screen.getByRole("combobox", { name: "文件庫" }) as HTMLSelectElement;
    // 自動 stays as the way back, and it does not promise Public source
    expect(Array.from(library.options).map((o) => o.text)).toEqual(["自動（Internal Insight）", "Internal Insight"]);
    expect(library).toHaveValue("Internal Insight");
    expect(screen.queryByText(/Public source/)).toBeNull();
    expect(screen.getByText("人工")).toBeInTheDocument();
  });

  it("shows 無 when there is no automatic value", () => {
    installFetch({});
    render(
      <Harness initial={makeCuration(1, { category: { value: null, auto: null, user: null } })} />,
    );
    expect(screen.getByRole("option", { name: "自動（無）" })).toBeInTheDocument();
  });
});

describe("CurationControls: failures", () => {
  it("503 shows the busy wording in red and keeps the old value", async () => {
    installFetch({ "PUT /api/reports/1/decision": () => json(503, { detail: "busy" }) });
    const saved = vi.fn();
    render(<Harness initial={makeCuration(1)} onSaved={saved} />);
    await userEvent.click(screen.getByRole("button", { name: "採用" }));
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent(BUSY_NOT_SAVED);
    expect(alert).toHaveClass("text-danger");
    expect(screen.getByRole("button", { name: "未決定" })).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByRole("button", { name: "採用" })).toHaveAttribute("aria-pressed", "false");
    expect(screen.getByRole("button", { name: "採用" })).toBeEnabled();
    expect(saved).not.toHaveBeenCalled();
    expect(console.error).toHaveBeenCalled();
  });

  it("409 shows the backend message and a select goes back to its old value", async () => {
    installFetch({
      "PUT /api/reports/1/classification": () => json(409, { detail: "這是僅限內部使用的文件，不能移到 Public source" }),
    });
    render(<Harness initial={makeCuration(1)} />);
    const library = screen.getByRole("combobox", { name: "文件庫" });
    await userEvent.selectOptions(library, "Internal Insight");
    expect(await screen.findByRole("alert")).toHaveTextContent("這是僅限內部使用的文件，不能移到 Public source");
    expect(library).toHaveValue("auto");
    expect(console.error).toHaveBeenCalled();
  });

  it("a network error is shown in red", async () => {
    installFetch({});
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new TypeError("down")));
    render(<Harness initial={makeCuration(1)} />);
    await userEvent.click(screen.getByRole("button", { name: "不採用" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("連不到後端");
  });

  it("a new save clears the old error", async () => {
    let n = 0;
    installFetch({
      "PUT /api/reports/1/decision": () =>
        ++n === 1 ? json(409, { detail: "不行" }) : result(makeCuration(1, { decision: "rejected" })),
    });
    render(<Harness initial={makeCuration(1)} />);
    await userEvent.click(screen.getByRole("button", { name: "採用" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("不行");
    await userEvent.click(screen.getByRole("button", { name: "不採用" }));
    await waitFor(() => expect(screen.queryByRole("alert")).toBeNull());
    expect(screen.getByRole("button", { name: "不採用" })).toHaveAttribute("aria-pressed", "true");
  });

  it("warnings from the server show in orange and the value is kept", async () => {
    installFetch({
      "PUT /api/reports/1/decision": () => result(makeCuration(1, { decision: "adopted" }), ["已儲存，但動態紀錄寫入失敗"]),
    });
    render(<Harness initial={makeCuration(1)} />);
    await userEvent.click(screen.getByRole("button", { name: "採用" }));
    const warning = await screen.findByText("已儲存，但動態紀錄寫入失敗");
    expect(warning).toHaveClass("text-warn");
    expect(screen.queryByRole("alert")).toBeNull();
    expect(screen.getByRole("button", { name: "採用" })).toHaveAttribute("aria-pressed", "true");
  });
});

describe("CurationControls: race guard", () => {
  function Switcher({ onSaved }: { onSaved: (c: Curation) => void }) {
    const [id, setId] = useState(1);
    const initial = id === 1 ? makeCuration(1) : makeCuration(2, { decision: "rejected" });
    return (
      <>
        <button type="button" onClick={() => setId(2)}>
          switch
        </button>
        <CurationControls reportId={id} curation={initial} reportStatus="summarized" onSaved={onSaved} />
      </>
    );
  }

  it("ignores an answer that arrives after the component switched to another report", async () => {
    let release: (r: Response) => void = () => {};
    const handler: FakeHandler = () => new Promise<Response>((resolve) => (release = resolve));
    installFetch({ "PUT /api/reports/1/decision": handler });
    const saved = vi.fn();
    render(<Switcher onSaved={saved} />);
    await userEvent.click(screen.getByRole("button", { name: "採用" }));
    expect(await screen.findByText("儲存中…")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "switch" }));
    // report 2 is shown, not saving, with its own value
    expect(screen.queryByText("儲存中…")).toBeNull();
    expect(screen.getByRole("button", { name: "不採用" })).toHaveAttribute("aria-pressed", "true");
    release(result(makeCuration(1, { decision: "adopted" })));
    await new Promise((r) => setTimeout(r, 20));
    expect(screen.getByRole("button", { name: "不採用" })).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByRole("button", { name: "採用" })).toHaveAttribute("aria-pressed", "false");
    expect(saved).not.toHaveBeenCalled();
  });

  it("ignores a failure that arrives after the switch", async () => {
    let release: (r: Response) => void = () => {};
    installFetch({ "PUT /api/reports/1/decision": () => new Promise<Response>((resolve) => (release = resolve)) });
    render(<Switcher onSaved={() => {}} />);
    await userEvent.click(screen.getByRole("button", { name: "採用" }));
    await userEvent.click(screen.getByRole("button", { name: "switch" }));
    release(json(409, { detail: "舊的錯誤" }));
    await new Promise((r) => setTimeout(r, 20));
    expect(screen.queryByRole("alert")).toBeNull();
  });
});
