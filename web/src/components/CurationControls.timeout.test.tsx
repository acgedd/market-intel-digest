import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { installFetch, json, type FakeHandler } from "../test/fakeFetch";
import { curation as makeCuration } from "../test/samples";
import { zh } from "../lib/i18n/zh";
import { CurationControls, SAVE_TIMEOUT_MS, TIMEOUT_MESSAGE } from "./CurationControls";

// the text moved into the catalog (i18n); the tests run in Chinese, as before
const RESYNC_FAILED = zh["curate.resync_failed"];

beforeEach(() => {
  vi.spyOn(console, "warn").mockImplementation(() => {});
  vi.spyOn(console, "error").mockImplementation(() => {});
});
afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

const adoptedAnswer = () =>
  json(200, { curation: makeCuration(1, { decision: "adopted" }), changed: true, warnings: [] });
const GET_CURATION = "GET /api/reports/1/curation";
const PUT = "PUT /api/reports/1/decision";
const lostAnswer = (): never => {
  throw new TypeError("network down");
};

/** A request that never answers; when aborted it rejects like a browser does (with the reason, or with a plain AbortError). */
function hangs(kind: "reason" | "abort-error"): FakeHandler {
  return (_url, init) =>
    new Promise<Response>((_resolve, reject) =>
      init.signal?.addEventListener("abort", () =>
        reject(kind === "reason" ? init.signal?.reason : new DOMException("aborted", "AbortError")),
      ),
    );
}

function setup(extra: { onLateSaved?: (id: number, c: unknown) => void; onError?: () => void } = {}, order: string[] = []) {
  const onSaveStart = vi.fn(() => order.push("start"));
  const onSaveEnd = vi.fn(() => order.push("end"));
  const view = render(
    <CurationControls
      reportId={1}
      curation={makeCuration(1)}
      reportStatus="summarized"
      onSaveStart={onSaveStart}
      onSaveEnd={onSaveEnd}
      {...extra}
    />,
  );
  return { order, onSaveStart, onSaveEnd, view };
}

describe("CurationControls: the save counter is released", () => {
  it.each([
    ["a 503", () => json(503, { detail: "忙碌" })],
    ["a 401", () => json(401, { detail: "請先登入" })],
  ])("after %s: start once, end once", async (_name, answer) => {
    installFetch({ [PUT]: answer });
    const { onSaveStart, onSaveEnd } = setup();
    await userEvent.click(screen.getByRole("button", { name: "採用" }));
    await waitFor(() => expect(onSaveEnd).toHaveBeenCalledTimes(1));
    expect(onSaveStart).toHaveBeenCalledTimes(1);
  });

  it("after a lost answer (status 0): it ends only after the check has answered", async () => {
    const order: string[] = [];
    installFetch({
      [PUT]: lostAnswer,
      [GET_CURATION]: () => {
        order.push("check");
        return json(200, { curation: makeCuration(1), history: [] });
      },
    });
    const { onSaveEnd } = setup({}, order);
    await userEvent.click(screen.getByRole("button", { name: "採用" }));
    await waitFor(() => expect(onSaveEnd).toHaveBeenCalledTimes(1));
    expect(order).toEqual(["start", "check", "end"]);
  });

  it("a lost answer on a row that was LEFT: the check still runs, onLateSaved hears the state, the save ends once after", async () => {
    const hold: { release: () => void } = { release: () => {} };
    const held = new Promise<void>((resolve) => (hold.release = resolve));
    installFetch({
      [PUT]: async () => {
        await held;
        return lostAnswer(); // the server saved, the answer was lost
      },
      [GET_CURATION]: () => json(200, { curation: makeCuration(1, { decision: "adopted" }), history: [] }),
    });
    const order: string[] = [];
    const onLateSaved = vi.fn((id: number, c: { decision: string }) => order.push(`late:${id}:${c.decision}`));
    const onSaveEnd = vi.fn(() => order.push("end"));
    function Host() {
      const [shown, setShown] = useState(true);
      return (
        <>
          <button type="button" onClick={() => setShown(false)}>
            leave
          </button>
          {shown && (
            <CurationControls
              reportId={1}
              curation={makeCuration(1)}
              reportStatus="summarized"
              onLateSaved={onLateSaved}
              onSaveEnd={onSaveEnd}
            />
          )}
        </>
      );
    }
    render(<Host />);
    await userEvent.click(screen.getByRole("button", { name: "採用" }));
    await userEvent.click(screen.getByRole("button", { name: "leave" }));
    hold.release();
    await waitFor(() => expect(onSaveEnd).toHaveBeenCalledTimes(1));
    expect(order).toEqual(["late:1:adopted", "end"]);
  });
});

describe("CurationControls: timeouts", () => {
  const fake = () => vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"], shouldAdvanceTime: true });
  const pass = (ms: number) =>
    act(async () => {
      vi.advanceTimersByTime(ms);
    });

  it.each(["reason", "abort-error"] as const)(
    "a save that never answers times out as an unconfirmed notice, is checked, and ends once (abort: %s)",
    async (kind) => {
      fake();
      const calls = installFetch({
        [PUT]: hangs(kind),
        [GET_CURATION]: () => json(200, { curation: makeCuration(1), history: [] }),
      });
      const onError = vi.fn();
      const { onSaveStart, onSaveEnd } = setup({ onError });
      await userEvent.click(screen.getByRole("button", { name: "採用" }));
      await waitFor(() => expect(onSaveStart).toHaveBeenCalledTimes(1));
      await pass(SAVE_TIMEOUT_MS - 1000);
      expect(onSaveEnd).not.toHaveBeenCalled();
      await pass(1000);
      await waitFor(() => expect(onSaveEnd).toHaveBeenCalledTimes(1));
      expect(onError).toHaveBeenCalledWith(1, TIMEOUT_MESSAGE, "unconfirmed");
      expect(calls.some((c) => c.method === "GET" && c.url.pathname === "/api/reports/1/curation")).toBe(true);
      expect(screen.getByRole("alert")).toHaveTextContent(TIMEOUT_MESSAGE);
      expect(screen.getByRole("button", { name: "採用" })).not.toHaveAttribute("aria-disabled"); // can save again
    },
  );

  it.each(["reason", "abort-error"] as const)(
    "a check (after a lost answer) that never answers times out too: the value may be old, the save ends once (abort: %s)",
    async (kind) => {
      fake();
      installFetch({ [PUT]: lostAnswer, [GET_CURATION]: hangs(kind) });
      const { onSaveEnd } = setup();
      await userEvent.click(screen.getByRole("button", { name: "採用" }));
      await waitFor(() => expect(screen.getByRole("alert")).toBeInTheDocument());
      expect(onSaveEnd).not.toHaveBeenCalled(); // waiting for the check
      await pass(SAVE_TIMEOUT_MS);
      await waitFor(() => expect(onSaveEnd).toHaveBeenCalledTimes(1));
      await waitFor(() => expect(screen.getByRole("alert")).toHaveTextContent(RESYNC_FAILED));
    },
  );

  it("a save that answers in time leaves no timer behind", async () => {
    fake();
    installFetch({ [PUT]: adoptedAnswer });
    const { onSaveEnd } = setup();
    await userEvent.click(screen.getByRole("button", { name: "採用" }));
    await waitFor(() => expect(onSaveEnd).toHaveBeenCalledTimes(1));
    expect(vi.getTimerCount()).toBe(0);
  });
});
