import { act, fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { REPORT_PDF_TIMEOUT_MS } from "../lib/timeout";
import { zh } from "../lib/i18n/zh";
import type { Curation } from "../lib/types";
import { ME, installFetch, json, type FakeCall, type FakeHandler } from "../test/fakeFetch";
import { fgCuration, fgDetail, pdfFile } from "../test/fullReportCSamples";
import { renderApp } from "../test/renderApp";
import { OPTIONS, curationItem, curationPage } from "../test/samples";

/**
 * Review fixes of full report C on the report detail page.
 *   R1  an upload of the report PDF that gets no answer: the report is read again, so a "processing" the server reached
 *       is shown, and the timeout is still shown
 *   R6  a report of an excluded site has no upload block (the server refuses it too)
 *   R8  a type or access saved in the curation panel updates the upload block and the personal-data notice at once
 */

const TITLE = "Market Report";
const ID = 7;
const DETAIL = `/api/reports/${ID}`;
const FAKE_TIMERS: Parameters<typeof vi.useFakeTimers>[0] = { toFake: ["setTimeout", "clearTimeout", "setInterval", "clearInterval"] };

beforeEach(() => {
  vi.spyOn(console, "warn").mockImplementation(() => {});
  vi.spyOn(console, "error").mockImplementation(() => {});
});
afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

interface Server {
  calls: FakeCall[];
  report: Record<string, unknown>;
  curation: Curation;
}

function install(
  change: Record<string, unknown> = {},
  routes: (s: Server) => Record<string, FakeHandler> = () => ({}),
  curation: Curation = fgCuration(ID),
): Server {
  localStorage.setItem("mir.lang", "zh-Hant");
  const server: Server = {
    calls: [],
    report: fgDetail(ID, { title: TITLE, ...change }) as unknown as Record<string, unknown>,
    curation,
  };
  server.calls = installFetch({
    "GET /api/auth/me": () => json(200, ME),
    "GET /api/reports/filters": () => json(200, OPTIONS),
    "GET /api/curation/reports": () => json(200, curationPage([curationItem(ID)])),
    [`GET ${DETAIL}/curation`]: () => json(200, { curation: server.curation, history: [] }),
    [`GET ${DETAIL}`]: () => json(200, server.report),
    ...routes(server),
  });
  return server;
}

async function open(
  change: Record<string, unknown> = {},
  routes?: (s: Server) => Record<string, FakeHandler>,
  curation?: Curation,
): Promise<Server> {
  const server = install(change, routes, curation);
  renderApp(`/reports/${ID}`);
  await screen.findByRole("heading", { name: TITLE });
  return server;
}

const tick = (ms: number) =>
  act(async () => {
    await vi.advanceTimersByTimeAsync(ms);
  });
async function settle() {
  for (let i = 0; i < 10; i++) await tick(0);
}

const detailGets = (calls: FakeCall[]) => calls.filter((c) => c.method === "GET" && c.url.pathname === DETAIL).length;
const uploadBlock = () => screen.queryByTestId("report-pdf-upload");
const personalData = () => screen.queryByTestId("personal-data");
const processing = () => screen.queryByTestId("report-pdf-processing");
const uploadError = () => screen.queryByTestId("report-pdf-upload-error");
const panel = () => within(screen.getByTestId("curation-panel"));

describe("R1 an upload of the report PDF that gets no answer", () => {
  it("R1 the report is read again: the processing the server reached is shown next to the timeout", async () => {
    const server = await open({}, (s) => ({
      // the server took the file and started reading it, but its answer never comes
      [`POST ${DETAIL}/report-pdf`]: (_url, init) => {
        s.report = { ...s.report, report_upload_status: "processing", has_pdf: true, pdf_source: "upload" };
        return new Promise<Response>((_resolve, reject) =>
          init.signal?.addEventListener("abort", () => reject(init.signal?.reason ?? new DOMException("aborted", "AbortError"))),
        );
      },
    }));
    await userEvent.setup({ applyAccept: false }).upload(screen.getByTestId("report-pdf-file"), pdfFile());
    vi.useFakeTimers(FAKE_TIMERS);
    fireEvent.click(screen.getByTestId("report-pdf-submit"));
    await settle();
    const before = detailGets(server.calls);
    expect(processing()).toBeNull();
    await tick(REPORT_PDF_TIMEOUT_MS + 100);
    await settle();
    expect(uploadError()).toHaveTextContent(zh["error.timeout"]);
    expect(detailGets(server.calls)).toBe(before + 1); // read again at once, not only by the 5-second polling
    expect(processing()).not.toBeNull();
    expect(uploadError()).toHaveTextContent(zh["error.timeout"]); // the failure stays shown
  });

  it("R1 a report the server never got stays as it was, with the timeout shown", async () => {
    const server = await open({}, () => ({
      [`POST ${DETAIL}/report-pdf`]: (_url, init) =>
        new Promise<Response>((_resolve, reject) =>
          init.signal?.addEventListener("abort", () => reject(init.signal?.reason ?? new DOMException("aborted", "AbortError"))),
        ),
    }));
    await userEvent.setup({ applyAccept: false }).upload(screen.getByTestId("report-pdf-file"), pdfFile());
    vi.useFakeTimers(FAKE_TIMERS);
    fireEvent.click(screen.getByTestId("report-pdf-submit"));
    await settle();
    const before = detailGets(server.calls);
    await tick(REPORT_PDF_TIMEOUT_MS + 100);
    await settle();
    expect(detailGets(server.calls)).toBe(before + 1);
    expect(processing()).toBeNull();
    expect(uploadError()).toHaveTextContent(zh["error.timeout"]);
    expect((screen.getByTestId("report-pdf-file") as HTMLInputElement).files?.[0]?.name).toBe("report.pdf");
  });

  it("R1 a refusal with an answer does not read the report again", async () => {
    const server = await open({}, () => ({
      [`POST ${DETAIL}/report-pdf`]: () => json(409, { detail: "上一份還在處理，請稍候", code: "busy" }),
    }));
    const before = detailGets(server.calls);
    await userEvent.setup({ applyAccept: false }).upload(screen.getByTestId("report-pdf-file"), pdfFile());
    await userEvent.click(screen.getByTestId("report-pdf-submit"));
    await waitFor(() => expect(uploadError()).toHaveTextContent("上一份還在處理，請稍候"));
    expect(detailGets(server.calls)).toBe(before);
  });
});

describe("R6 a report of an excluded site", () => {
  it("R6 has no upload block", async () => {
    await open({ status: "excluded", status_reason: "排除網域" });
    expect(uploadBlock()).toBeNull();
  });

  it("R6 a Full Report that is not excluded keeps it", async () => {
    await open();
    expect(uploadBlock()).not.toBeNull();
  });
});

describe("R8 a classification saved on the detail page", () => {
  function saves(change: (s: Server, body: Record<string, unknown>) => Curation): (s: Server) => Record<string, FakeHandler> {
    return (s) => ({
      [`PUT ${DETAIL}/classification`]: (_url, init) => {
        s.curation = { ...change(s, JSON.parse(String(init.body)) as Record<string, unknown>), updated_at: "2026-12-19T01:00:00.000Z" };
        return json(200, { curation: s.curation, changed: true, warnings: [] });
      },
    });
  }

  it("R8 typing the report News removes the upload block and the personal-data notice at once", async () => {
    await open(
      {},
      saves((s) => ({
        ...s.curation,
        content_type: { value: "news", auto: "full_report", user: "news" },
        report_access: { value: null, auto: "form_required", user: null },
      })),
    );
    expect(uploadBlock()).not.toBeNull();
    expect(personalData()).not.toBeNull();
    await userEvent.selectOptions(await panel().findByRole("combobox", { name: zh["curate.type"] }), "news");
    await waitFor(() => expect(uploadBlock()).toBeNull());
    expect(personalData()).toBeNull();
    expect(screen.getByTestId("detail-content-type")).toHaveTextContent("News");
  });

  it("R8 choosing 需提供個人資料 by hand shows the notice at once", async () => {
    await open(
      { report_access: "free", form_page_url: null, form_fields: [] },
      saves((s) => ({ ...s.curation, report_access: { value: "form_required", auto: "free", user: "form_required" } })),
      fgCuration(ID, false, "free"),
    );
    expect(personalData()).toBeNull();
    await userEvent.selectOptions(await panel().findByRole("combobox", { name: zh["curate.access"] }), "form_required");
    await waitFor(() => expect(personalData()).not.toBeNull());
    expect(screen.getByTestId("detail-report-access")).toHaveTextContent(zh["access.form_required"]);
    expect(uploadBlock()).not.toBeNull();
  });

  it("R8 typing a News item Full Report by hand shows the upload block at once", async () => {
    await open(
      { content_type: "news", report_access: null, summary_source: null, download_pending: false },
      saves((s) => ({
        ...s.curation,
        content_type: { value: "full_report", auto: "news", user: "full_report" },
        report_access: { value: "unknown", auto: null, user: null },
      })),
      fgCuration(ID, false, null, "news"),
    );
    expect(uploadBlock()).toBeNull();
    await userEvent.selectOptions(await panel().findByRole("combobox", { name: zh["curate.type"] }), "full_report");
    await waitFor(() => expect(uploadBlock()).not.toBeNull());
  });
});
