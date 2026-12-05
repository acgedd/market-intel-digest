import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { CurationControls } from "../components/CurationControls";
import { CurationPanel } from "../components/CurationPanel";
import { installFetch, json } from "../test/fakeFetch";
import { curation } from "../test/samples";
import { MAX_NOTICES, NoticeList, NoticeProvider, useNotices } from "./notices";

beforeEach(() => {
  vi.spyOn(console, "warn").mockImplementation(() => {});
  vi.spyOn(console, "error").mockImplementation(() => {});
});
afterEach(() => vi.unstubAllGlobals());

function Pusher() {
  const { pushError } = useNotices();
  return (
    <>
      <button type="button" onClick={() => pushError(3, "不行")}>
        push3
      </button>
      <button type="button" onClick={() => pushError(4, "壞了")}>
        push4
      </button>
    </>
  );
}

describe("notices", () => {
  it("shows one notice per failure, the same one twice only once, each can be dismissed", async () => {
    render(
      <NoticeProvider>
        <NoticeList />
        <Pusher />
      </NoticeProvider>,
    );
    await userEvent.click(screen.getByRole("button", { name: "push3" }));
    await userEvent.click(screen.getByRole("button", { name: "push3" }));
    await userEvent.click(screen.getByRole("button", { name: "push4" }));
    const notices = screen.getAllByTestId("app-notice");
    expect(notices).toHaveLength(2);
    expect(notices[0]).toHaveTextContent("報告 #3 儲存失敗：不行");
    expect(notices[1]).toHaveTextContent("報告 #4 儲存失敗：壞了");
    // the failed-save notice uses the danger colours of the theme
    expect(notices[0]).toHaveClass("text-danger", "bg-danger-base/20");
    await userEvent.click(within(notices[0]).getByRole("button", { name: "關閉報告 #3 的通知" }));
    expect(screen.getAllByTestId("app-notice")).toHaveLength(1);
    expect(screen.getByTestId("app-notice")).toHaveTextContent("報告 #4");
  });

  it("keeps only the newest few", async () => {
    // the ids must differ, or the same failure would be shown once
    function Many() {
      const { pushError } = useNotices();
      return (
        <button
          type="button"
          onClick={() => {
            for (let i = 0; i < MAX_NOTICES + 3; i++) pushError(i, "多");
          }}
        >
          many
        </button>
      );
    }
    render(
      <NoticeProvider>
        <NoticeList />
        <Many />
      </NoticeProvider>,
    );
    await userEvent.click(screen.getByRole("button", { name: "many" }));
    const shown = screen.getAllByTestId("app-notice");
    expect(shown).toHaveLength(MAX_NOTICES);
    expect(shown.at(-1)).toHaveTextContent(`#${MAX_NOTICES + 2}`);
    // the older ones are not dropped silently
    expect(screen.getByTestId("notice-older")).toHaveTextContent("另有 3 則較早的失敗訊息");
    // dismissing a shown one brings the next older one back and updates the line
    await userEvent.click(screen.getAllByRole("button", { name: /^關閉報告/ })[0]);
    expect(screen.getAllByTestId("app-notice")).toHaveLength(MAX_NOTICES);
    expect(screen.getByTestId("notice-older")).toHaveTextContent("另有 2 則較早的失敗訊息");
  });

  it("the list is a labelled region that stays in the accessibility tree and is sticky; margin only with notices", async () => {
    render(
      <NoticeProvider>
        <NoticeList />
        <Pusher />
      </NoticeProvider>,
    );
    const region = screen.getByRole("region", { name: "儲存失敗通知" });
    // nothing to show: still there (not display: none via empty:hidden), no margin
    expect(region.className).not.toContain("empty:hidden");
    expect(region).not.toHaveClass("mb-3");
    expect(region.querySelector('[aria-live="polite"]')).not.toBeNull();
    expect(region).toHaveClass("sticky", "z-10");
    expect(screen.queryByTestId("notice-older")).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "push3" }));
    expect(screen.getByRole("region", { name: "儲存失敗通知" })).toHaveClass("mb-3");
    expect(screen.getByRole("region", { name: "儲存失敗通知" })).toBe(region); // the same element: always mounted
    await userEvent.click(screen.getByRole("button", { name: "關閉報告 #3 的通知" }));
    expect(region).not.toHaveClass("mb-3");
  });

  it("a notice that the answer was lost says it cannot be confirmed, not that the save failed", async () => {
    function Both() {
      const { pushError } = useNotices();
      return (
        <>
          <button type="button" onClick={() => pushError(3, "連不到後端", "unconfirmed")}>
            lost
          </button>
          <button type="button" onClick={() => pushError(3, "連不到後端")}>
            failed
          </button>
        </>
      );
    }
    render(
      <NoticeProvider>
        <NoticeList />
        <Both />
      </NoticeProvider>,
    );
    await userEvent.click(screen.getByRole("button", { name: "lost" }));
    expect(screen.getByTestId("app-notice")).toHaveTextContent("報告 #3 無法確認是否已儲存：連不到後端");
    expect(screen.getByTestId("app-notice")).not.toHaveTextContent("儲存失敗");
    // the same text with another kind is another notice
    await userEvent.click(screen.getByRole("button", { name: "failed" }));
    expect(screen.getAllByTestId("app-notice")).toHaveLength(2);
  });

  it("clearReport removes every notice of that report and no other", async () => {
    function Clearer() {
      const { clearReport } = useNotices();
      return (
        <button type="button" onClick={() => clearReport(3)}>
          clear3
        </button>
      );
    }
    render(
      <NoticeProvider>
        <NoticeList />
        <Pusher />
        <Clearer />
      </NoticeProvider>,
    );
    await userEvent.click(screen.getByRole("button", { name: "push3" }));
    await userEvent.click(screen.getByRole("button", { name: "push4" }));
    await userEvent.click(screen.getByRole("button", { name: "clear3" }));
    const left = screen.getAllByTestId("app-notice");
    expect(left).toHaveLength(1);
    expect(left[0]).toHaveTextContent("報告 #4");
  });

  it("without a provider, pushing does nothing and nothing crashes", async () => {
    render(<Pusher />);
    await act(async () => {
      await userEvent.click(screen.getByRole("button", { name: "push3" }));
    });
    expect(screen.queryByTestId("app-notice")).toBeNull();
  });
});

describe("CurationPanel with the provider", () => {
  function Harness() {
    const [shown, setShown] = useState(true);
    return (
      <NoticeProvider>
        <NoticeList />
        <button type="button" onClick={() => setShown(false)}>
          leave
        </button>
        {shown && <CurationPanel reportId={1} reportStatus="summarized" />}
      </NoticeProvider>
    );
  }

  it("a save that fails after the user left the detail page is still shown", async () => {
    let release: (r: Response) => void = () => {};
    const held = new Promise<Response>((resolve) => (release = resolve));
    installFetch({
      "GET /api/reports/1/curation": () => json(200, { curation: curation(1), history: [] }),
      "PUT /api/reports/1/decision": () => held,
    });
    render(<Harness />);
    await userEvent.click(await screen.findByRole("button", { name: "採用" }));
    await userEvent.click(screen.getByRole("button", { name: "leave" }));
    expect(screen.queryByTestId("curation-panel")).toBeNull();
    expect(screen.queryByTestId("app-notice")).toBeNull();
    release(json(503, { detail: "x" }));
    await waitFor(() => expect(screen.getByTestId("app-notice")).toHaveTextContent("報告 #1 儲存失敗：系統忙碌"));
  });

  it("a lost answer: the notice says it cannot be confirmed, and goes away when the check finds it saved", async () => {
    let gets = 0;
    installFetch({
      "GET /api/reports/1/curation": () =>
        json(200, { curation: curation(1, { decision: ++gets === 1 ? "undecided" : "adopted" }), history: [] }),
      "PUT /api/reports/1/decision": () => {
        throw new TypeError("down");
      },
    });
    render(<Harness />);
    await userEvent.click(await screen.findByRole("button", { name: "採用" }));
    // the check finds the server did save: the notice must not stay
    await waitFor(() => expect(screen.getByRole("button", { name: "採用" })).toHaveAttribute("aria-pressed", "true"));
    await waitFor(() => expect(screen.queryByTestId("app-notice")).toBeNull());
  });

  it("a lost answer with nothing saved keeps the notice (cannot confirm)", async () => {
    installFetch({
      "GET /api/reports/1/curation": () => json(200, { curation: curation(1), history: [] }),
      "PUT /api/reports/1/decision": () => {
        throw new TypeError("down");
      },
    });
    render(<Harness />);
    await userEvent.click(await screen.findByRole("button", { name: "採用" }));
    expect(await screen.findByTestId("app-notice")).toHaveTextContent("報告 #1 無法確認是否已儲存：");
    await new Promise((r) => setTimeout(r, 30));
    expect(screen.getByTestId("app-notice")).toBeInTheDocument();
  });

  it("a later successful save of the same report clears its failure notice", async () => {
    let puts = 0;
    installFetch({
      // the quiet refresh after a save reads what the server has
      "GET /api/reports/1/curation": () =>
        json(200, { curation: curation(1, { decision: puts >= 2 ? "adopted" : "undecided" }), history: [] }),
      "PUT /api/reports/1/decision": () =>
        ++puts === 1
          ? json(409, { detail: "已被排除" })
          : json(200, { curation: curation(1, { decision: "adopted" }), changed: true, warnings: [] }),
    });
    render(<Harness />);
    await userEvent.click(await screen.findByRole("button", { name: "採用" }));
    expect(await screen.findByTestId("app-notice")).toHaveTextContent("報告 #1 儲存失敗：已被排除");
    await userEvent.click(screen.getByRole("button", { name: "採用" }));
    await waitFor(() => expect(screen.getByRole("button", { name: "採用" })).toHaveAttribute("aria-pressed", "true"));
    expect(screen.queryByTestId("app-notice")).toBeNull();
  });

  it("a late success of an OLDER save does not clear a NEWER failure of the same report", async () => {
    const hold = (() => {
      const box: { release: (r: Response) => void } = { release: () => {} };
      return { box, promise: new Promise<Response>((resolve) => (box.release = resolve)) };
    })();
    let puts = 0;
    installFetch({
      "PUT /api/reports/1/decision": () =>
        ++puts === 1 ? hold.promise : json(409, { detail: "新的失敗" }),
    });
    function Row() {
      const { pushError } = useNotices();
      const [n, setN] = useState(0);
      return (
        <>
          <button type="button" onClick={() => setN((v) => v + 1)}>
            remount
          </button>
          <CurationControls key={n} reportId={1} curation={curation(1)} reportStatus="summarized" onError={pushError} />
        </>
      );
    }
    render(
      <NoticeProvider>
        <NoticeList />
        <Row />
      </NoticeProvider>,
    );
    await userEvent.click(screen.getByRole("button", { name: "採用" })); // save A: its answer is held
    await userEvent.click(screen.getByRole("button", { name: "remount" })); // the row is left and comes back
    await userEvent.click(screen.getByRole("button", { name: "採用" })); // save B fails
    expect(await screen.findByTestId("app-notice")).toHaveTextContent("報告 #1 儲存失敗：新的失敗");
    hold.box.release(json(200, { curation: curation(1, { decision: "adopted" }), changed: true, warnings: [] }));
    await new Promise((r) => setTimeout(r, 40));
    // A succeeded late; B's failure is newer than A's start, so it stays
    expect(screen.getByTestId("app-notice")).toHaveTextContent("新的失敗");
  });

  it("a late success of an OLDER save does not clear a NEWER failure with the SAME message (one notice, newest key)", async () => {
    const hold = (() => {
      const box: { release: (r: Response) => void } = { release: () => {} };
      return { box, promise: new Promise<Response>((resolve) => (box.release = resolve)) };
    })();
    let puts = 0;
    installFetch({
      "PUT /api/reports/1/decision": () => {
        puts++;
        if (puts === 2) return hold.promise; // save A: held
        return json(409, { detail: "一樣的失敗" }); // saves 1 and B fail with the very same message
      },
    });
    function Row() {
      const { pushError } = useNotices();
      const [n, setN] = useState(0);
      return (
        <>
          <button type="button" onClick={() => setN((v) => v + 1)}>
            remount
          </button>
          <CurationControls key={n} reportId={1} curation={curation(1)} reportStatus="summarized" onError={pushError} />
        </>
      );
    }
    render(
      <NoticeProvider>
        <NoticeList />
        <Row />
      </NoticeProvider>,
    );
    await userEvent.click(screen.getByRole("button", { name: "採用" })); // save 1 fails: notice (key 1)
    expect(await screen.findByTestId("app-notice")).toHaveTextContent("一樣的失敗");
    await userEvent.click(screen.getByRole("button", { name: "採用" })); // save A starts (after notice 1), held
    await userEvent.click(screen.getByRole("button", { name: "remount" })); // the row is left and comes back
    await userEvent.click(screen.getByRole("button", { name: "採用" })); // save B fails with the same message
    await waitFor(() => expect(puts).toBe(3));
    await new Promise((r) => setTimeout(r, 20));
    expect(screen.getAllByTestId("app-notice")).toHaveLength(1); // still shown only once
    hold.box.release(json(200, { curation: curation(1, { decision: "adopted" }), changed: true, warnings: [] }));
    await new Promise((r) => setTimeout(r, 40));
    // A succeeded late, but B's failure is newer than A's start: it stays
    expect(screen.getByTestId("app-notice")).toHaveTextContent("一樣的失敗");
  });

  it("the same failure pushed again moves to the end, so the display limit never hides the newest one", async () => {
    function Many() {
      const { pushError } = useNotices();
      return (
        <>
          <button type="button" onClick={() => pushError(100, "一樣")}>
            first
          </button>
          <button
            type="button"
            onClick={() => {
              for (let i = 0; i < MAX_NOTICES; i++) pushError(i, "別的");
            }}
          >
            others
          </button>
        </>
      );
    }
    render(
      <NoticeProvider>
        <NoticeList />
        <Many />
      </NoticeProvider>,
    );
    await userEvent.click(screen.getByRole("button", { name: "first" })); // the oldest
    await userEvent.click(screen.getByRole("button", { name: "others" })); // MAX_NOTICES newer ones: it is cut off
    expect(screen.queryByText(/#100/)).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "first" })); // the same failure again: newest now
    const shown = screen.getAllByTestId("app-notice");
    expect(shown).toHaveLength(MAX_NOTICES);
    expect(shown.at(-1)).toHaveTextContent("報告 #100 儲存失敗：一樣");
    expect(screen.getAllByText(/#100/)).toHaveLength(1); // still shown only once
  });

  it("a failure while the panel is open shows both in the panel and as a notice", async () => {
    installFetch({
      "GET /api/reports/1/curation": () => json(200, { curation: curation(1), history: [] }),
      "PUT /api/reports/1/decision": () => json(409, { detail: "已被排除" }),
    });
    render(<Harness />);
    await userEvent.click(await screen.findByRole("button", { name: "採用" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("已被排除");
    expect(screen.getByTestId("app-notice")).toHaveTextContent("報告 #1 儲存失敗：已被排除");
  });
});
