import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { installFetch, json } from "../test/fakeFetch";
import { curation as makeCuration } from "../test/samples";
import { CurationControls } from "./CurationControls";

beforeEach(() => {
  vi.spyOn(console, "warn").mockImplementation(() => {});
  vi.spyOn(console, "error").mockImplementation(() => {});
});
afterEach(() => vi.unstubAllGlobals());

const answer = (id: number, decision: "adopted" | "rejected" | "undecided") =>
  json(200, { curation: makeCuration(id, { decision }), changed: true, warnings: [] });

function pending() {
  const box: { release: (r: Response) => void } = { release: () => {} };
  const promise = () => new Promise<Response>((resolve) => (box.release = resolve));
  return { box, promise };
}

function Switcher({ onSaved, onLateSaved }: { onSaved: () => void; onLateSaved: (id: number, c: unknown) => void }) {
  const [id, setId] = useState(1);
  return (
    <>
      <button type="button" onClick={() => setId(2)}>
        to2
      </button>
      <CurationControls
        reportId={id}
        curation={id === 1 ? makeCuration(1) : makeCuration(2, { decision: "rejected" })}
        reportStatus="summarized"
        onSaved={onSaved}
        onLateSaved={onLateSaved}
      />
    </>
  );
}

describe("CurationControls: onLateSaved", () => {
  it("a normal save calls onSaved, not onLateSaved", async () => {
    installFetch({ "PUT /api/reports/1/decision": () => answer(1, "adopted") });
    const onSaved = vi.fn();
    const onLateSaved = vi.fn();
    render(
      <CurationControls
        reportId={1}
        curation={makeCuration(1)}
        reportStatus="summarized"
        onSaved={onSaved}
        onLateSaved={onLateSaved}
      />,
    );
    await userEvent.click(screen.getByRole("button", { name: "採用" }));
    await waitFor(() => expect(onSaved).toHaveBeenCalledTimes(1));
    expect(onLateSaved).not.toHaveBeenCalled();
  });

  it("a save that succeeds after the row was unmounted reports the report id and the new state", async () => {
    const p = pending();
    installFetch({ "PUT /api/reports/1/decision": p.promise });
    const onSaved = vi.fn();
    const onLateSaved = vi.fn();
    const { unmount } = render(
      <CurationControls
        reportId={1}
        curation={makeCuration(1)}
        reportStatus="summarized"
        onSaved={onSaved}
        onLateSaved={onLateSaved}
      />,
    );
    await userEvent.click(screen.getByRole("button", { name: "採用" }));
    unmount();
    p.box.release(answer(1, "adopted"));
    await waitFor(() => expect(onLateSaved).toHaveBeenCalledWith(1, expect.objectContaining({ decision: "adopted" })));
    expect(onSaved).not.toHaveBeenCalled();
  });

  it("a save that succeeds after the switch to another report is reported with ITS id, and the new row is not touched", async () => {
    const p = pending();
    installFetch({ "PUT /api/reports/1/decision": p.promise });
    const onSaved = vi.fn();
    const onLateSaved = vi.fn();
    render(<Switcher onSaved={onSaved} onLateSaved={onLateSaved} />);
    await userEvent.click(screen.getByRole("button", { name: "採用" }));
    await userEvent.click(screen.getByRole("button", { name: "to2" }));
    p.box.release(answer(1, "adopted"));
    await waitFor(() => expect(onLateSaved).toHaveBeenCalledWith(1, expect.objectContaining({ report_id: 1 })));
    // wrong-row protection stays: report 2 still shows its own value and was not announced as saved
    expect(screen.getByRole("button", { name: "不採用" })).toHaveAttribute("aria-pressed", "true");
    expect(onSaved).not.toHaveBeenCalled();
  });

  it("the check after a lost answer, when the row is gone, also reports what the server has", async () => {
    const put = pending();
    const check = pending();
    installFetch({
      "PUT /api/reports/1/decision": () => {
        // the answer is lost, but only after the user moved on (the unmount happens before the error)
        return put.promise().then(() => {
          throw new TypeError("down");
        });
      },
      "GET /api/reports/1/curation": check.promise,
    });
    const onLateSaved = vi.fn();
    const { rerender } = render(
      <CurationControls reportId={1} curation={makeCuration(1)} reportStatus="summarized" onLateSaved={onLateSaved} />,
    );
    await userEvent.click(screen.getByRole("button", { name: "採用" }));
    put.box.release(json(200, {}));
    // the network error arrives while the row is still here: the check starts; then the row goes away
    await waitFor(() => expect(screen.getByRole("alert")).toHaveTextContent("連不到後端"));
    rerender(<div />); // the controls are unmounted
    check.box.release(json(200, { curation: makeCuration(1, { decision: "adopted" }), history: [] }));
    await waitFor(() => expect(onLateSaved).toHaveBeenCalledWith(1, expect.objectContaining({ decision: "adopted" })));
  });
});

describe("CurationControls: onError kind", () => {
  it("a network error is 'unconfirmed'; a refusal from the server has no kind", async () => {
    installFetch({
      "PUT /api/reports/1/decision": () => {
        throw new TypeError("down");
      },
      "PUT /api/reports/2/decision": () => json(409, { detail: "不行" }),
      "GET /api/reports/1/curation": () => json(200, { curation: makeCuration(1), history: [] }),
    });
    const onError = vi.fn();
    const { unmount } = render(
      <CurationControls reportId={1} curation={makeCuration(1)} reportStatus="summarized" onError={onError} />,
    );
    await userEvent.click(screen.getByRole("button", { name: "採用" }));
    await waitFor(() => expect(onError).toHaveBeenCalledTimes(1));
    expect(onError).toHaveBeenCalledWith(1, expect.stringContaining("連不到後端"), "unconfirmed");
    unmount();

    const onError2 = vi.fn();
    render(<CurationControls reportId={2} curation={makeCuration(2)} reportStatus="summarized" onError={onError2} />);
    await userEvent.click(screen.getByRole("button", { name: "採用" }));
    await waitFor(() => expect(onError2).toHaveBeenCalledTimes(1));
    expect(onError2).toHaveBeenCalledWith(2, "不行");
  });
});
