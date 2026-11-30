import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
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
