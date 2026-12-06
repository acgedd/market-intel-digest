import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { installFetch, json } from "../test/fakeFetch";
import { curation as makeCuration } from "../test/samples";
import { zh } from "../lib/i18n/zh";
import { CurationControls } from "./CurationControls";

// the texts moved into the catalog (i18n); the tests run in Chinese, as before
const BUSY_NOT_SAVED = zh["curate.busy_not_saved"];
const RESYNC_FAILED = zh["curate.resync_failed"];

beforeEach(() => {
  vi.spyOn(console, "warn").mockImplementation(() => {});
  vi.spyOn(console, "error").mockImplementation(() => {});
});
afterEach(() => vi.unstubAllGlobals());

const answer = (decision: "adopted" | "rejected" | "undecided") =>
  json(200, { curation: makeCuration(1, { decision }), changed: true, warnings: [] });

function Switcher({ onError }: { onError: (id: number, m: string) => void }) {
  const [id, setId] = useState(1);
  const initial = id === 1 ? makeCuration(1) : makeCuration(2, { decision: "rejected" });
  return (
    <>
      <button type="button" onClick={() => setId(2)}>
        to2
      </button>
      <button type="button" onClick={() => setId(1)}>
        to1
      </button>
      <CurationControls reportId={id} curation={initial} reportStatus="summarized" onError={onError} />
    </>
  );
}

function pending() {
  const box: { release: (r: Response) => void } = { release: () => {} };
  const promise = () => new Promise<Response>((resolve) => (box.release = resolve));
  return { box, promise };
}

describe("CurationControls: onError", () => {
  it("gets the report id and the message of a failed save", async () => {
    installFetch({ "PUT /api/reports/1/decision": () => json(409, { detail: "不行" }) });
    const onError = vi.fn();
    render(<CurationControls reportId={1} curation={makeCuration(1)} reportStatus="summarized" onError={onError} />);
    await userEvent.click(screen.getByRole("button", { name: "採用" }));
    await screen.findByRole("alert");
    expect(onError).toHaveBeenCalledWith(1, "不行");
  });

  it("a 503 gives the busy wording", async () => {
    installFetch({ "PUT /api/reports/1/decision": () => json(503, { detail: "x" }) });
    const onError = vi.fn();
    render(<CurationControls reportId={1} curation={makeCuration(1)} reportStatus="summarized" onError={onError} />);
    await userEvent.click(screen.getByRole("button", { name: "採用" }));
    await screen.findByRole("alert");
    expect(onError).toHaveBeenCalledWith(1, BUSY_NOT_SAVED);
  });

  it("a 401 is not reported (the app goes to the login page)", async () => {
    installFetch({ "PUT /api/reports/1/decision": () => json(401, { detail: "請先登入" }) });
    const onError = vi.fn();
    render(<CurationControls reportId={1} curation={makeCuration(1)} reportStatus="summarized" onError={onError} />);
    await userEvent.click(screen.getByRole("button", { name: "採用" }));
    await waitFor(() => expect(screen.queryByText("儲存中…")).toBeNull());
    expect(onError).not.toHaveBeenCalled();
  });

  it("a failure after the switch to another report is logged and reported, but nothing is shown", async () => {
    const p = pending();
    installFetch({ "PUT /api/reports/1/decision": p.promise });
    const onError = vi.fn();
    render(<Switcher onError={onError} />);
    await userEvent.click(screen.getByRole("button", { name: "採用" }));
    await userEvent.click(screen.getByRole("button", { name: "to2" }));
    p.box.release(json(409, { detail: "舊的錯誤" }));
    await waitFor(() => expect(onError).toHaveBeenCalledWith(1, "舊的錯誤"));
    expect(screen.queryByRole("alert")).toBeNull();
    expect(console.error).toHaveBeenCalledWith("[curation]", 1, "decision", "舊的錯誤");
  });

  it("a failure after unmount is still logged and reported", async () => {
    const p = pending();
    installFetch({ "PUT /api/reports/1/decision": p.promise });
    const onError = vi.fn();
    const { unmount } = render(
      <CurationControls reportId={1} curation={makeCuration(1)} reportStatus="summarized" onError={onError} />,
    );
    await userEvent.click(screen.getByRole("button", { name: "採用" }));
    unmount();
    p.box.release(json(409, { detail: "晚到的錯誤" }));
    await waitFor(() => expect(onError).toHaveBeenCalledWith(1, "晚到的錯誤"));
    expect(console.error).toHaveBeenCalledWith("[curation]", 1, "decision", "晚到的錯誤");
  });
});

describe("CurationControls: following the state", () => {
  it("going to another report and back never leaves 儲存中… stuck, and the old answer is ignored", async () => {
    const p = pending();
    installFetch({ "PUT /api/reports/1/decision": p.promise });
    render(<Switcher onError={() => {}} />);
    await userEvent.click(screen.getByRole("button", { name: "採用" }));
    await screen.findByText("儲存中…");
    await userEvent.click(screen.getByRole("button", { name: "to2" }));
    await userEvent.click(screen.getByRole("button", { name: "to1" }));
    expect(screen.queryByText("儲存中…")).toBeNull();
    expect(screen.getByRole("button", { name: "採用" })).not.toHaveAttribute("aria-disabled");
    p.box.release(answer("adopted"));
    await new Promise((r) => setTimeout(r, 20));
    // the answer belonged to a save the user left: the prop value stays
    expect(screen.getByRole("button", { name: "未決定" })).toHaveAttribute("aria-pressed", "true");
  });

  it("the saved answer is kept when the parent hands in a new curation object during the save", async () => {
    const p = pending();
    installFetch({ "PUT /api/reports/1/decision": p.promise });
    function Parent() {
      const [c, setC] = useState(makeCuration(1));
      return (
        <>
          <button type="button" onClick={() => setC(makeCuration(1))}>
            reload
          </button>
          <CurationControls reportId={1} curation={c} reportStatus="summarized" />
        </>
      );
    }
    render(<Parent />);
    await userEvent.click(screen.getByRole("button", { name: "採用" }));
    await userEvent.click(screen.getByRole("button", { name: "reload" }));
    p.box.release(answer("adopted"));
    await waitFor(() => expect(screen.getByRole("button", { name: "採用" })).toHaveAttribute("aria-pressed", "true"));
  });

  it("after a network error it asks the server and follows what was saved, while the error stays", async () => {
    const calls = installFetch({
      "PUT /api/reports/1/decision": () => {
        throw new TypeError("down");
      },
      "GET /api/reports/1/curation": () =>
        json(200, { curation: makeCuration(1, { decision: "adopted" }), history: [] }),
    });
    const onSaved = vi.fn();
    render(<CurationControls reportId={1} curation={makeCuration(1)} reportStatus="summarized" onSaved={onSaved} />);
    await userEvent.click(screen.getByRole("button", { name: "採用" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("連不到後端");
    await waitFor(() => expect(screen.getByRole("button", { name: "採用" })).toHaveAttribute("aria-pressed", "true"));
    expect(screen.getByRole("alert")).toHaveTextContent("連不到後端");
    expect(onSaved).toHaveBeenCalledWith(expect.objectContaining({ decision: "adopted" }));
    expect(calls.some((c) => c.method === "GET" && c.url.pathname === "/api/reports/1/curation")).toBe(true);
  });

  it("after a network error with nothing saved, the controls stay and onSaved is not called", async () => {
    installFetch({
      "PUT /api/reports/1/decision": () => {
        throw new TypeError("down");
      },
      "GET /api/reports/1/curation": () => json(200, { curation: makeCuration(1), history: [] }),
    });
    const onSaved = vi.fn();
    render(<CurationControls reportId={1} curation={makeCuration(1)} reportStatus="summarized" onSaved={onSaved} />);
    await userEvent.click(screen.getByRole("button", { name: "採用" }));
    await screen.findByRole("alert");
    await new Promise((r) => setTimeout(r, 20));
    expect(screen.getByRole("button", { name: "未決定" })).toHaveAttribute("aria-pressed", "true");
    expect(onSaved).not.toHaveBeenCalled();
  });

  it("when the check after a network error fails too, the red text says the shown value may be old", async () => {
    installFetch({
      "PUT /api/reports/1/decision": () => {
        throw new TypeError("down");
      },
      "GET /api/reports/1/curation": () => {
        throw new TypeError("still down");
      },
    });
    render(<CurationControls reportId={1} curation={makeCuration(1)} reportStatus="summarized" />);
    await userEvent.click(screen.getByRole("button", { name: "採用" }));
    await waitFor(() => expect(screen.getByRole("alert")).toHaveTextContent(RESYNC_FAILED));
    expect(screen.getByRole("alert")).toHaveTextContent("連不到後端");
    expect(RESYNC_FAILED).toBe("目前顯示的值可能不是最新的，請重新整理");
    // said once
    expect(screen.getByRole("alert").textContent?.split(RESYNC_FAILED)).toHaveLength(2);
  });

  it("a server error (not a network error) does not get that extra sentence", async () => {
    installFetch({ "PUT /api/reports/1/decision": () => json(409, { detail: "不行" }) });
    render(<CurationControls reportId={1} curation={makeCuration(1)} reportStatus="summarized" />);
    await userEvent.click(screen.getByRole("button", { name: "採用" }));
    expect(await screen.findByRole("alert")).not.toHaveTextContent(RESYNC_FAILED);
  });

  it("the live region is a normal element (no display: contents) and stays mounted", async () => {
    installFetch({
      "PUT /api/reports/1/decision": () =>
        json(200, { curation: makeCuration(1, { decision: "adopted" }), changed: true, warnings: ["動態紀錄沒寫進去"] }),
    });
    render(<CurationControls reportId={1} curation={makeCuration(1)} reportStatus="summarized" />);
    const region = screen.getByRole("status");
    expect(region).not.toHaveClass("contents");
    await userEvent.click(screen.getByRole("button", { name: "採用" }));
    expect(await screen.findByText("動態紀錄沒寫進去")).toBeInTheDocument();
    expect(screen.getByRole("status")).toBe(region);
    expect(region).toContainElement(screen.getByText("動態紀錄沒寫進去"));
  });

  it("an error from the server (409) does not ask the server again", async () => {
    const calls = installFetch({ "PUT /api/reports/1/decision": () => json(409, { detail: "不行" }) });
    render(<CurationControls reportId={1} curation={makeCuration(1)} reportStatus="summarized" />);
    await userEvent.click(screen.getByRole("button", { name: "採用" }));
    await screen.findByRole("alert");
    expect(calls.filter((c) => c.method === "GET")).toHaveLength(0);
  });
});
