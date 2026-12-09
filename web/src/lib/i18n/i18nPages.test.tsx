/**
 * i18n on the real pages (docs/features/i18n.feature): L-01, L-02, L-04, L-05, L-06, L-07, L-08, L-09, L-13, L-15.
 * Everything goes through the app router (renderApp) with a fake fetch; the language is stored in localStorage
 * first, as a browser that chose it earlier would have it. Data in the fixtures is ASCII (see test/i18nKit.tsx).
 */
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { FramedNotice } from "../../components/FramedNotice";
import { ACTIVITY_SAMPLE, CJK, ERROR_CODES, EXCLUDED_CASES, LANG_KEY, OMITTED_CODES } from "../../test/i18nContract";
import {
  REPORT_TITLE, allRoutes, codedRow, detailFixture, firstCjkLine, newsletterFixture, openPage, quiet, settingsFixture,
  stubStream, storeLang, uiText,
} from "../../test/i18nKit";
import { FakeEventSource, row } from "../../test/fakeEventSource";
import { installFetch, json, noContent } from "../../test/fakeFetch";
import { renderApp } from "../../test/renderApp";

beforeEach(() => {
  quiet();
  stubStream();
});
afterEach(() => {
  vi.unstubAllGlobals();
});

const noCjk = (what: string) => {
  const hit = firstCjkLine(uiText());
  if (hit !== null) throw new Error(`${what}: Chinese is still on the page, near: ${hit}`);
};

const radio = (name: string) => screen.findByRole("radio", { name });

// ---------- L-01 / L-02: the switch on the settings page ----------

describe("language switch (L-01, L-02)", () => {
  it("L-01 settings has a radiogroup 'Language' with two radios 中文 and English; English is selected", async () => {
    await openPage("/settings", "en", () => screen.findByRole("radiogroup", { name: "Language" }));
    const group = screen.getByRole("radiogroup", { name: "Language" });
    const radios = within(group).getAllByRole("radio");
    expect(radios.map((r) => r.getAttribute("aria-label") ?? r.textContent)).toEqual(["中文", "English"]);
    expect(within(group).getByRole("radio", { name: "English" })).toBeChecked();
    expect(within(group).getByRole("radio", { name: "中文" })).not.toBeChecked();
  });

  it("L-01 in Chinese the group is named 語言 and the radios keep the same names", async () => {
    await openPage("/settings", "zh-Hant", () => screen.findByRole("radiogroup", { name: "語言" }));
    const group = screen.getByRole("radiogroup", { name: "語言" });
    expect(within(group).getByRole("radio", { name: "中文" })).toBeChecked();
    expect(within(group).getByRole("radio", { name: "English" })).not.toBeChecked();
  });

  it("L-01 choosing 中文 changes sidebar, page title and buttons at once, with no request and no save button", async () => {
    const calls = await openPage("/settings", "en", () => screen.findByTestId("next-run"));
    expect(screen.getByRole("link", { name: "Live Activity" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Review & Classify" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Settings" })).toBeInTheDocument();
    await act(async () => {
      await new Promise((r) => setTimeout(r, 50));
    });
    const before = calls.length;

    await userEvent.click(await radio("中文"));

    expect(await screen.findByRole("link", { name: "即時動態" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "挑選與歸類" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "電子報" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "設定", level: 1 })).toBeInTheDocument();
    expect(screen.getByRole("radiogroup", { name: "語言" })).toBeInTheDocument();
    expect(screen.getByRole("radio", { name: "中文" })).toBeChecked();
    expect(screen.queryByRole("link", { name: "Live Activity" })).toBeNull();
    expect(calls.length).toBe(before);
    expect(calls.filter((c) => c.method !== "GET")).toEqual([]);
  });

  it("L-01 and back: choosing English changes everything to English again", async () => {
    await openPage("/settings", "zh-Hant", () => screen.findByTestId("next-run"));
    await userEvent.click(await radio("English"));
    expect(await screen.findByRole("link", { name: "Live Activity" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Settings", level: 1 })).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "即時動態" })).toBeNull();
    noCjk("settings after switching to English");
  });

  it("L-02 the choice is written to localStorage and <html lang> follows (L-11)", async () => {
    await openPage("/settings", "en", () => screen.findByTestId("next-run"));
    expect(document.documentElement.lang).toBe("en");
    await userEvent.click(await radio("中文"));
    expect(localStorage.getItem(LANG_KEY)).toBe("zh-Hant");
    expect(document.documentElement.lang).toBe("zh-Hant");
    await userEvent.click(await radio("English"));
    expect(localStorage.getItem(LANG_KEY)).toBe("en");
    expect(document.documentElement.lang).toBe("en");
  });

  it("L-02 the choice stays after signing out: the login page is in the chosen language", async () => {
    installFetch(allRoutes({ "POST /api/auth/logout": () => noContent() }));
    storeLang("zh-Hant");
    renderApp("/settings");
    await screen.findByTestId("next-run");
    await userEvent.click(screen.getByRole("button", { name: "登出" }));
    expect(await screen.findByLabelText("帳號")).toBeInTheDocument();
    expect(localStorage.getItem(LANG_KEY)).toBe("zh-Hant");
    expect(screen.getByRole("button", { name: "登入" })).toBeInTheDocument();
  });

  it("L-02 after a reload (a new render) the page is still in the chosen language", async () => {
    const first = await openPage("/settings", "en", () => screen.findByTestId("next-run"));
    expect(first.length).toBeGreaterThan(0);
    await userEvent.click(await radio("中文"));
    cleanupRender();
    installFetch(allRoutes());
    renderApp("/settings"); // nothing but localStorage carries over
    // waitFor, not findBy + expect: the page re-renders when its data arrives and can replace the heading in between
    await waitFor(() => expect(screen.getByRole("heading", { name: "設定", level: 1 })).toBeInTheDocument());
    await waitFor(() => expect(screen.getByRole("radio", { name: "中文" })).toBeChecked());
  });
});

const cleanupRender = () => cleanup();

// ---------- L-03: default ----------

describe("first visit (L-03)", () => {
  it.each([[null], ["fr"], [""], ["zh"]])("L-03 stored language %j: the login page is in English", async (stored) => {
    installFetch({ "GET /api/auth/me": () => json(401, { detail: "請先登入" }) });
    storeLang(stored);
    renderApp("/login");
    expect(await screen.findByLabelText("Username")).toBeInTheDocument();
    expect(screen.getByLabelText("Password")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Sign in" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Market Intelligence Dashboard" })).toBeInTheDocument();
    noCjk("login page, first visit");
    expect(document.documentElement.lang).toBe("en");
  });
});

// ---------- L-04: English pages have no Chinese ----------

// Every step name the backend writes into activity_log today (copied from lib/steps.ts as it was before i18n; that file
// will give keys instead of Chinese names, so the list is kept here on purpose).
const STEPS = [
  "search",
  "search_query",
  "search_run",
  "search_fallback",
  "exclude_existing",
  "extract",
  "extract_run",
  "date_check",
  "date_check_run",
  "filter",
  "filter_run",
  "filter_result",
  "filter_reset",
  "summarize",
  "summarize_run",
  "summarize_result",
  "summarize_reset",
  "quality",
  "quality_run",
  "pipeline_step",
  "pipeline_run",
  "review_file",
  "manual_spotcheck_file",
  "ev_inventory_file",
  "llm_ping",
  "auth",
  "summarize_en",
  "summarize_en_result",
  "curate_decision",
  "curate_classify",
  "export",
  "db_migrate",
  "api_error",
  "dev_fake",
];

function activityItems() {
  const items = STEPS.map((step, i) =>
    row(100 - i, { step, reason: null, input_tokens: 10, output_tokens: 5, cache_read_tokens: 2, cache_write_tokens: 1, cost_usd: 0.021 }),
  );
  items.push(row(200, { step: "extract", status: "error", error: "HTTP 404", reason: null }));
  return items;
}

describe("English pages have no Chinese (L-04)", () => {
  it("L-04 login page, also with an error shown", async () => {
    installFetch({
      "GET /api/auth/me": () => json(401, { detail: "請先登入" }),
      "POST /api/auth/login": () => json(401, { detail: "帳號或密碼錯誤", code: ERROR_CODES.wrongPassword }),
    });
    storeLang("en");
    renderApp("/login");
    noCjk("login page");
    await userEvent.type(await screen.findByLabelText("Username"), "tester");
    await userEvent.type(screen.getByLabelText("Password"), "a-password-123");
    await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
    expect(await screen.findByRole("alert")).toBeInTheDocument();
    noCjk("login page with a wrong password");
  });

  it("L-04 live activity: every known step has an English name; header, counters and buttons are English", async () => {
    await openPage("/activity", "en", () => screen.findAllByTestId("activity-row"), {
      "GET /api/activity": () => json(200, { items: activityItems(), page: 1, page_size: 100, total: 40 }),
    });
    const rows = screen.getAllByTestId("activity-row");
    expect(rows.length).toBe(STEPS.length + 1);
    for (const step of STEPS) {
      const named = rows.map((r) => r.querySelector(`[title="${step}"]`)).find(Boolean) as HTMLElement | undefined;
      expect(named, `row of step ${step}`).toBeTruthy();
      expect(named!.textContent, `step ${step} must have an English name`).not.toBe(step);
    }
    await act(async () => FakeEventSource.last().open());
    noCjk("live activity");
  });

  it("L-04 upload page: form, labels, list statuses and the checks that run before sending", async () => {
    await openPage("/upload", "en", () => screen.findAllByTestId("upload-row"));
    noCjk("upload page");
    const form = document.querySelector("form")!;
    fireEvent.submit(form);
    await waitFor(() => expect(screen.queryAllByRole("alert").length).toBeGreaterThan(0));
    noCjk("upload page, empty form submitted");
    const input = document.querySelector("input[type=file]") as HTMLInputElement;
    for (const name of ["old.doc", "macro.xlsm", "note.txt", "empty.pdf"]) {
      fireEvent.change(input, { target: { files: [new File([name === "empty.pdf" ? "" : "x"], name)] } });
      noCjk(`upload page, file ${name}`);
    }
  });

  it("L-04 review & classify: cards, labels, filters, count row, decision and classification controls", async () => {
    await openPage("/curate", "en", () => screen.findAllByTestId("curate-row"));
    expect(screen.getAllByTestId("curate-row").length).toBe(6);
    noCjk("curate page");
  });

  it("L-04 review & classify: the old address with Chinese filter values works and the page is English", async () => {
    await openPage("/curate?relevance=低&reader=研發&decision=undecided", "en", () => screen.findAllByTestId("curate-row"));
    noCjk("curate page with Chinese filter values in the address");
  });

  it("L-04 report detail: sections, status labels, evidence table, readers, English-version button", async () => {
    await openPage("/reports/1", "en", () => screen.findByTestId("number-evidence"));
    expect(screen.getByRole("heading", { name: REPORT_TITLE })).toBeInTheDocument();
    noCjk("report detail");
  });

  it("L-04 newsletter: tabs, buttons, status labels, the list of reports left out", async () => {
    const excluded = EXCLUDED_CASES.map((c, i) => ({
      id: 10 + i, title: `Excluded report ${i}`, reason: c.reason, reader: c.code.endsWith("over_cap") ? "研發" : null, code: c.code, params: c.params,
    }));
    await openPage("/newsletter", "en", () => screen.findByTestId("excluded-list"), {
      "GET /api/newsletter": () => json(200, newsletterFixture(excluded)),
    });
    await screen.findByTestId("planned-list");
    noCjk("newsletter");
  });

  it("L-04 settings: schedule, limits, topics, run list, status words", async () => {
    await openPage("/settings", "en", () => screen.findByTestId("next-run"));
    await screen.findByTestId("runs-table");
    noCjk("settings");
  });

  it("L-04 settings: unsaved-change notices and the run-now confirmation", async () => {
    await openPage("/settings", "en", () => screen.findByTestId("next-run"));
    fireEvent.change(document.querySelector("input[type=number]")!, { target: { value: "5" } });
    noCjk("settings after a change");
    const groupsBefore = new Set(screen.queryAllByRole("group"));
    await userEvent.click(screen.getByRole("button", { name: /Run now/ }));
    const added = screen.getAllByRole("group").filter((g) => !groupsBefore.has(g));
    expect(added.length).toBe(1);
    noCjk("settings, run-now confirmation");
  });

  it("L-04 settings when the server cannot run now: the reasons are English", async () => {
    await openPage("/settings", "en", () => screen.findByTestId("next-run"), {
      "GET /api/settings": () => json(200, settingsFixture({ scheduler_active: false, budget: { month_spent_usd: 12, monthly_limit_usd: 10, exceeded: true } })),
    });
    await screen.findByTestId("run-now-blocked");
    noCjk("settings, blocked");
  });

  it("L-04 not found page and the 404 inside the app", async () => {
    installFetch(allRoutes());
    storeLang("en");
    renderApp("/no/such/page");
    expect(await screen.findByRole("heading", { level: 1 })).toBeInTheDocument();
    noCjk("not found page");
  });

  it("L-04 the app header and the menu in English (sign out, collapse menu, five items)", async () => {
    await openPage("/activity", "en", () => screen.findByRole("link", { name: "Settings" }));
    for (const name of ["Live Activity", "Upload", "Review & Classify", "Newsletter", "Settings"]) {
      expect(screen.getByRole("link", { name: name })).toBeInTheDocument();
    }
    expect(screen.getByRole("button", { name: "Sign out" })).toBeInTheDocument();
    expect(screen.getByText("Market Intelligence Dashboard")).toBeInTheDocument();
    noCjk("layout");
  });

  it("L-04 data stays as it is: titles and summaries are shown in the original language", async () => {
    const chinese = detailFixture();
    await openPage("/reports/1", "en", () => screen.findByTestId("number-evidence"), {
      "GET /api/reports/1": () => json(200, { ...chinese, title: "市場報告標題", summary: "這是原文摘要，不翻譯。" }),
    });
    expect(screen.getByRole("heading", { name: "市場報告標題" })).toBeInTheDocument();
    expect(screen.getByText("這是原文摘要，不翻譯。")).toBeInTheDocument();
  });
});

// ---------- L-05: fixed values ----------

describe("fixed values (L-05)", () => {
  const cards = () => screen.getAllByTestId("curate-row");

  it("L-05 relevance 高/中/低 and readers 業務/研發/PM/主管 are shown in English on the cards", async () => {
    await openPage("/curate", "en", () => screen.findAllByTestId("curate-row"));
    const [one, two, three] = cards();
    expect(within(one).getByText("High")).toBeInTheDocument();
    expect(within(two).getByText("Medium")).toBeInTheDocument();
    expect(within(three).getByText("Low")).toBeInTheDocument();
    const all = cards().map((c) => c.textContent).join(" ");
    for (const word of ["Sales", "R&D", "PM", "Executive"]) expect(all, word).toContain(word);
    for (const word of ["高", "中", "低", "業務", "研發", "主管"]) expect(all, word).not.toContain(word);
  });

  it("L-05 in Chinese the same cards show 高 中 低 and the Chinese reader names", async () => {
    await openPage("/curate", "zh-Hant", () => screen.findAllByTestId("curate-row"));
    const all = cards().map((c) => c.textContent).join(" ");
    for (const word of ["高", "中", "低", "業務", "研發", "主管"]) expect(all, word).toContain(word);
    expect(all).not.toMatch(/\b(High|Medium|Sales|Executive)\b/);
  });

  it("L-05 the default list asks the API for 高 and 中, the same as in Chinese", async () => {
    const calls = await openPage("/curate", "en", () => screen.findAllByTestId("curate-row"));
    const list = calls.filter((c) => c.url.pathname === "/api/curation/reports" && c.url.searchParams.get("page_size") !== "1");
    expect(list.length).toBeGreaterThan(0);
    expect(list[0].url.searchParams.getAll("relevance")).toEqual(["高", "中"]);
    expect(screen.getByTestId("where").textContent).toBe("/curate");
  });

  it("L-05 filtering by relevance Low sends 低 to the API and puts 低 (not Low) in the address", async () => {
    const calls = await openPage("/curate", "en", () => screen.findAllByTestId("curate-row"));
    await userEvent.click(screen.getByRole("checkbox", { name: /Low/ }));
    await waitFor(() => expect(decodeURIComponent(screen.getByTestId("where").textContent ?? "")).toContain("relevance=低"));
    expect(screen.getByTestId("where").textContent).not.toMatch(/Low/);
    const list = calls.filter((c) => c.url.pathname === "/api/curation/reports" && c.url.searchParams.get("page_size") !== "1");
    expect(list.at(-1)!.url.searchParams.getAll("relevance")).toEqual(["高", "中", "低"]);
  });

  it("L-05 filtering by the reader Sales puts 業務 in the address and in the API query", async () => {
    const calls = await openPage("/curate", "en", () => screen.findAllByTestId("curate-row"));
    const option = screen.getAllByRole("option", { name: "Sales" })[0];
    const select = option.closest("select")!;
    await userEvent.selectOptions(select, option);
    await waitFor(() => expect(decodeURIComponent(screen.getByTestId("where").textContent ?? "")).toContain("reader=業務"));
    const list = calls.filter((c) => c.url.pathname === "/api/curation/reports" && c.url.searchParams.get("page_size") !== "1");
    expect(list.at(-1)!.url.searchParams.get("primary_reader")).toBe("業務");
  });

  it("L-05 an address made in Chinese mode still works in English: same API query, boxes ticked", async () => {
    const calls = await openPage("/curate?relevance=低&reader=研發", "en", () => screen.findAllByTestId("curate-row"));
    const list = calls.filter((c) => c.url.pathname === "/api/curation/reports" && c.url.searchParams.get("page_size") !== "1");
    expect(list[0].url.searchParams.getAll("relevance")).toEqual(["低"]);
    expect(list[0].url.searchParams.get("primary_reader")).toBe("研發");
    expect(screen.getByRole("checkbox", { name: /Low/ })).toBeChecked();
    expect(screen.getByRole("checkbox", { name: /High/ })).not.toBeChecked();
  });

  it("L-05 the report detail shows the reader names in English too", async () => {
    await openPage("/reports/1", "en", () => screen.findByTestId("number-evidence"));
    const text = document.body.textContent ?? "";
    for (const word of ["Sales", "R&D", "PM", "Executive"]) expect(text, word).toContain(word);
    expect(text).not.toMatch(/Product management|Executives/);
    expect(firstCjkLine(uiText())).toBeNull();
  });

  it("L-05 the newsletter page names the readers in English", async () => {
    await openPage("/newsletter", "en", () => screen.findByTestId("planned-list"));
    expect(document.body.textContent).not.toMatch(/[業研主]/);
  });
});

// ---------- L-06: backend errors ----------

describe("backend errors (L-06)", () => {
  async function loginWith(res: () => Response, lang: "en" | "zh-Hant" = "en") {
    installFetch({ "GET /api/auth/me": () => json(401, { detail: "請先登入" }), "POST /api/auth/login": res });
    storeLang(lang);
    renderApp("/login");
    await userEvent.type(await screen.findByLabelText(lang === "en" ? "Username" : "帳號"), "tester");
    await userEvent.type(screen.getByLabelText(lang === "en" ? "Password" : "密碼"), "a-password-123");
    await userEvent.click(screen.getByRole("button", { name: lang === "en" ? "Sign in" : "登入" }));
    return screen.findByRole("alert");
  }

  async function runNowWith(res: () => Response) {
    installFetch(allRoutes({ "PUT /api/settings/run-now": res }));
    storeLang("en");
    renderApp("/settings");
    await screen.findByTestId("next-run");
    const groupsBefore = new Set(screen.queryAllByRole("group"));
    await userEvent.click(screen.getByRole("button", { name: /Run now/ }));
    const added = screen.getAllByRole("group").filter((g) => !groupsBefore.has(g));
    await userEvent.click(within(added[0]).getAllByRole("button")[0]);
    return screen.findByRole("alert");
  }

  it("L-06 wrong password in English: 'Incorrect username or password'", async () => {
    const alert = await loginWith(() => json(401, { detail: "帳號或密碼錯誤", code: ERROR_CODES.wrongPassword }));
    expect(alert).toHaveTextContent("Incorrect username or password");
    expect(alert.textContent).not.toMatch(CJK);
    expect(alert.textContent).not.toContain(ERROR_CODES.wrongPassword);
  });

  it("L-06 wrong password in Chinese: 帳號或密碼錯誤", async () => {
    const alert = await loginWith(() => json(401, { detail: "帳號或密碼錯誤", code: ERROR_CODES.wrongPassword }), "zh-Hant");
    expect(alert).toHaveTextContent("帳號或密碼錯誤");
  });

  it("L-06 a code the page does not know shows the backend's own text, never the code and never blank", async () => {
    const alert = await loginWith(() => json(429, { detail: "登入失敗太多次，請 15 分鐘後再試", code: "zz.not_in_the_catalog", params: { minutes: 15 } }));
    expect(alert).toHaveTextContent("登入失敗太多次，請 15 分鐘後再試");
    expect(alert.textContent).not.toContain("zz.not_in_the_catalog");
  });

  it("L-06 an error without any code shows the backend's text", async () => {
    const alert = await loginWith(() => json(429, { detail: "登入失敗太多次，請 15 分鐘後再試" }));
    expect(alert).toHaveTextContent("登入失敗太多次，請 15 分鐘後再試");
  });

  it("L-06 a code with a Chinese detail the app has no entry for does not turn into the raw code even in English", async () => {
    const alert = await loginWith(() => json(500, { detail: "內部錯誤", code: "also.unknown" }));
    expect(alert.textContent?.trim()).not.toBe("");
    expect(alert.textContent).not.toContain("also.unknown");
  });

  it("L-06 the monthly AI limit (429) is explained in English", async () => {
    const alert = await runNowWith(() =>
      json(429, { detail: "本月 AI 花費已達上限，不能立即執行", code: ERROR_CODES.budgetExceeded, params: { limit_usd: 10, spent_usd: 12.3 } }),
    );
    expect(alert.textContent?.trim().length).toBeGreaterThan(10);
    expect(alert.textContent).not.toMatch(CJK);
    expect(alert.textContent).not.toContain(ERROR_CODES.budgetExceeded);
  });

  it("L-06 'a collection is already running' (409) is explained in English", async () => {
    const alert = await runNowWith(() => json(409, { detail: "已經有一次蒐集在執行", code: ERROR_CODES.runAlreadyRunning }));
    expect(alert.textContent?.trim().length).toBeGreaterThan(10);
    expect(alert.textContent).not.toMatch(CJK);
  });

  it("L-06 the same 429 in Chinese shows Chinese", async () => {
    installFetch(
      allRoutes({
        "PUT /api/settings/run-now": () => json(429, { detail: "本月 AI 花費已達上限，不能立即執行", code: ERROR_CODES.budgetExceeded, params: { limit_usd: 10 } }),
      }),
    );
    storeLang("zh-Hant");
    renderApp("/settings");
    await screen.findByTestId("next-run");
    const groupsBefore = new Set(screen.queryAllByRole("group"));
    await userEvent.click(screen.getByRole("button", { name: "立即執行一次" }));
    const added = screen.getAllByRole("group").filter((g) => !groupsBefore.has(g));
    await userEvent.click(within(added[0]).getAllByRole("button")[0]);
    expect(await screen.findByRole("alert")).toHaveTextContent(/上限/);
  });

  it("L-06 a lost connection is explained in English (client-side message, no Chinese)", async () => {
    const alert = await loginWith(() => {
      throw new TypeError("Failed to fetch");
    });
    expect(alert.textContent).toMatch(/Can.t reach the server/i);
    expect(alert.textContent).not.toMatch(CJK);
  });

  it("L-06 a reply that is not JSON is explained in English", async () => {
    const alert = await loginWith(() => new Response("<html>bad gateway</html>", { status: 502, headers: { "content-type": "text/html" } }));
    expect(alert.textContent?.trim()).not.toBe("");
    expect(alert.textContent).not.toMatch(CJK);
  });

  it("L-06 the loading failure screens (retry) are English too", async () => {
    installFetch(allRoutes({ "GET /api/newsletter": () => json(500, { detail: "內部錯誤，請稍後再試", code: "server.internal" }) }));
    storeLang("en");
    renderApp("/newsletter");
    await screen.findByRole("button", { name: "Retry" });
    expect(screen.getByRole("alert").textContent).not.toMatch(/server\.internal/);
  });
});

// ---------- L-07: live activity ----------

describe("live activity (L-07)", () => {
  const sample = (id: number, change = {}) =>
    codedRow(id, {
      step: "search_run",
      reason: "搜尋完成：找到 12 篇，留下 5 篇",
      reason_code: ACTIVITY_SAMPLE.code,
      reason_params: { ...ACTIVITY_SAMPLE.params },
      ...change,
    });

  async function openActivity(lang: "en" | "zh-Hant", items = [sample(3), codedRow(2, { reason: "舊的中文原因，沒有代碼" }), codedRow(1, { reason: "代碼不明的原因", reason_code: "zz.unknown_code" })]) {
    await openPage("/activity", lang, () => screen.findAllByTestId("activity-row"), {
      "GET /api/activity": () => json(200, { items, page: 1, page_size: 100, total: items.length }),
    });
    return screen.getAllByTestId("activity-row");
  }

  it("L-07 English: a new coded row has an English step name and an English reason with its numbers", async () => {
    const [coded] = await openActivity("en");
    expect(coded.textContent).not.toMatch(CJK);
    expect(coded.textContent).toContain("12");
    expect(coded.textContent).toMatch(/\b5\b/);
  });

  it("L-07 Chinese: the same row shows Chinese, with the same numbers", async () => {
    const [coded] = await openActivity("zh-Hant");
    expect(coded.textContent).toMatch(CJK);
    expect(coded.textContent).toContain("12");
    expect(coded.textContent).toMatch(/\b5\b/);
  });

  it("L-07 an old row without a code keeps its Chinese reason in English mode", async () => {
    const rows = await openActivity("en");
    expect(rows[1]).toHaveTextContent("舊的中文原因，沒有代碼");
  });

  it("L-07 a row from before the migration (no reason_code field at all) shows its reason as it was", async () => {
    await openPage("/activity", "en", () => screen.findAllByTestId("activity-row"), {
      "GET /api/activity": () => json(200, { items: [row(1, { reason: "Plain old reason" })], page: 1, page_size: 100, total: 1 }),
    });
    expect(screen.getByTestId("activity-row")).toHaveTextContent("Plain old reason");
  });

  it("L-07 an unknown code shows the stored reason, not the code", async () => {
    const rows = await openActivity("en");
    expect(rows[2]).toHaveTextContent("代碼不明的原因");
    expect(rows[2].textContent).not.toContain("zz.unknown_code");
  });

  it("L-07 reason_params of null (a code that needs no numbers) still shows an English reason", async () => {
    const [coded] = await openActivity("en", [sample(1, { reason_params: null })]);
    expect(coded.textContent).not.toMatch(CJK);
    expect(coded.textContent).not.toContain("undefined");
    expect(coded.textContent).not.toMatch(/\{\w+\}/);
  });

  it("L-07 a row that arrives live (SSE) with a code is shown in English", async () => {
    await openActivity("en", [codedRow(1, { reason: "Plain old reason" })]);
    act(() => FakeEventSource.last().open());
    act(() => FakeEventSource.last().activity(sample(2)));
    const rows = screen.getAllByTestId("activity-row");
    expect(rows).toHaveLength(2);
    expect(rows[0].textContent).not.toMatch(CJK);
    expect(rows[0].textContent).toContain("12");
  });

  it("L-07 an error row keeps the stored error text as data", async () => {
    await openActivity("en", [codedRow(1, { status: "error", error: "HTTP 404", reason: null })]);
    expect(screen.getByTestId("activity-error")).toHaveTextContent("HTTP 404");
  });
});

// ---------- L-08: texts computed by the backend ----------

describe("texts the backend computes (L-08)", () => {
  async function detailWith(code: string | null, reason: string | null, lang: "en" | "zh-Hant" = "en") {
    const base = detailFixture(code);
    const evidence = base.number_evidence.map((e) => (e.omitted ? { ...e, omitted_reason: reason, omitted_code: code } : e));
    await openPage("/reports/1", lang, () => screen.findByTestId("number-evidence"), {
      "GET /api/reports/1": () => json(200, { ...base, number_evidence: evidence }),
    });
    return within(screen.getByTestId("number-evidence")).getAllByTestId("evidence-row");
  }

  const OMITTED_TEXT: Record<string, string> = {
    "omitted.see_source": "對照省略：請看原文連結",
    "omitted.see_sharepoint": "對照省略：請看 SharePoint 上的原檔",
    "omitted.internal_no_public": "對照省略：內部購買報告，沒有公開原文",
  };

  it("L-08 omitted.see_source reads 'Comparison omitted: see the source link' in English", async () => {
    const rows = await detailWith("omitted.see_source", OMITTED_TEXT["omitted.see_source"]);
    expect(rows.at(-1)!.textContent).toMatch(/Comparison omitted: see the source link/);
    expect(rows.at(-1)!.textContent).not.toMatch(CJK);
  });

  it("L-08 omitted.see_sharepoint is English and names SharePoint", async () => {
    const rows = await detailWith("omitted.see_sharepoint", OMITTED_TEXT["omitted.see_sharepoint"]);
    expect(rows.at(-1)!.textContent).toMatch(/Comparison omitted/);
    expect(rows.at(-1)!.textContent).toContain("SharePoint");
    expect(rows.at(-1)!.textContent).not.toMatch(CJK);
  });

  it("L-08 omitted.internal_no_public is English and says there is no public original", async () => {
    const rows = await detailWith("omitted.internal_no_public", OMITTED_TEXT["omitted.internal_no_public"]);
    expect(rows.at(-1)!.textContent).toMatch(/Comparison omitted/);
    expect(rows.at(-1)!.textContent).toMatch(/internal/i);
    expect(rows.at(-1)!.textContent).not.toMatch(CJK);
  });

  it.each(OMITTED_CODES)("L-08 %s in Chinese shows the same Chinese text as before", async (code) => {
    const rows = await detailWith(code, OMITTED_TEXT[code], "zh-Hant");
    expect(rows.at(-1)!.textContent).toContain(OMITTED_TEXT[code]);
  });

  it("L-08 an unknown omitted code shows the backend's text", async () => {
    const rows = await detailWith("omitted.something_new", "對照省略：新的說明");
    expect(rows.at(-1)!.textContent).toContain("對照省略：新的說明");
  });

  it("L-08 an old reply (omitted_code missing) shows the backend's text", async () => {
    const base = detailFixture();
    const evidence = base.number_evidence.map((e) => {
      const { omitted_code: _gone, ...rest } = e as typeof e & { omitted_code?: string };
      return e.omitted ? { ...rest, omitted_reason: "對照省略：請看原文連結" } : e;
    });
    await openPage("/reports/1", "en", () => screen.findByTestId("number-evidence"), {
      "GET /api/reports/1": () => json(200, { ...base, number_evidence: evidence }),
    });
    expect(screen.getByTestId("number-evidence").textContent).toContain("對照省略：請看原文連結");
  });

  describe("newsletter: why a report was left out", () => {
    async function excludedList(lang: "en" | "zh-Hant") {
      const excluded = EXCLUDED_CASES.map((c, i) => ({
        id: 10 + i, title: `Excluded report ${i}`, reason: c.reason, reader: c.code.endsWith("over_cap") ? "研發" : null, code: c.code, params: c.params,
      }));
      await openPage("/newsletter", lang, () => screen.findByTestId("excluded-list"), {
        "GET /api/newsletter": () => json(200, newsletterFixture(excluded)),
      });
      return within(screen.getByTestId("excluded-list")).getAllByRole("listitem");
    }

    it.each(EXCLUDED_CASES.map((c, i) => [c.code, i] as const))("L-08 %s is English in English mode", async (_code, i) => {
      const items = await excludedList("en");
      expect(items).toHaveLength(EXCLUDED_CASES.length);
      expect(items[i].textContent).not.toMatch(CJK);
      expect(items[i].textContent).toContain(`Excluded report ${i}`);
    });

    it("L-08 the numbers in the params are shown: kept report #7 and the cap of 8", async () => {
      const items = await excludedList("en");
      const dup = EXCLUDED_CASES.findIndex((c) => c.code.endsWith("duplicate"));
      const cap = EXCLUDED_CASES.findIndex((c) => c.code.endsWith("over_cap"));
      expect(items[dup].textContent).toContain("7");
      expect(items[cap].textContent).toContain("8");
      expect(items[cap].textContent).toContain("R&D");
    });

    it.each(EXCLUDED_CASES.map((c, i) => [c.reason, i] as const))("L-08 in Chinese %s is shown as before", async (reason, i) => {
      const items = await excludedList("zh-Hant");
      expect(items[i].textContent).toContain(reason);
    });

    it("L-08 an excluded entry with an unknown code shows the backend's reason", async () => {
      await openPage("/newsletter", "en", () => screen.findByTestId("excluded-list"), {
        "GET /api/newsletter": () =>
          json(200, newsletterFixture([{ id: 1, title: "Excluded report", reason: "新的原因", reader: null, code: "newsletter.excluded.brand_new", params: {} } as never])),
      });
      expect(screen.getByTestId("excluded-list")).toHaveTextContent("新的原因");
    });

    it("L-08 an old reply without code or params shows the reason as it was", async () => {
      await openPage("/newsletter", "en", () => screen.findByTestId("excluded-list"), {
        "GET /api/newsletter": () => json(200, newsletterFixture([{ id: 1, title: "Excluded report", reason: "還沒有摘要", reader: null }])),
      });
      expect(screen.getByTestId("excluded-list")).toHaveTextContent("還沒有摘要");
    });
  });

  it("L-08 the newsletter content itself is not translated: the draft is shown as the backend wrote it", async () => {
    await openPage("/newsletter", "en", () => screen.findByTestId("planned-list"), {
      "GET /api/newsletter": () => {
        const s = newsletterFixture();
        s.readers[1].draft!.markdown = "# 研發電子報（2026-12-01）\n\n## 本期重點\n\n- 重點一\n";
        return json(200, s);
      },
    });
    await userEvent.click(screen.getByRole("tab", { name: new RegExp("RD", "i") }));
    const editor = document.querySelector("textarea") as HTMLTextAreaElement;
    expect(editor.value).toContain("## 本期重點");
  });
});

// ---------- L-09: Chinese unchanged ----------

describe("Chinese mode is unchanged (L-09)", () => {
  it("L-09 the review page shows 挑選與歸類 and the count row 待挑選 / 本週新增 / 已採用", async () => {
    await openPage("/curate", "zh-Hant", () => screen.findAllByTestId("curate-row"));
    expect(screen.getByRole("heading", { name: "挑選與歸類" })).toBeInTheDocument();
    expect(screen.getByTestId("count-undecided")).toHaveTextContent("待挑選");
    expect(screen.getByTestId("count-this-week")).toHaveTextContent("本週新增");
    expect(screen.getByTestId("count-adopted")).toHaveTextContent("已採用");
    expect(screen.getByRole("button", { name: "登出" })).toBeInTheDocument();
  });

  it("L-09 English mode count row says 'Need to review' and 'New this week'", async () => {
    await openPage("/curate", "en", () => screen.findAllByTestId("curate-row"));
    expect(screen.getByTestId("count-undecided")).toHaveTextContent("Need to review");
    expect(screen.getByTestId("count-this-week")).toHaveTextContent("New this week");
    expect(screen.getByTestId("count-adopted")).toHaveTextContent("Adopted");
    expect(screen.getByRole("heading", { name: "Review & Classify" })).toBeInTheDocument();
  });

  it("L-09 status labels: 需人工確認 in Chinese, 'Needs manual check' in English (not 'Need to review')", async () => {
    await openPage("/curate", "zh-Hant", () => screen.findAllByTestId("curate-row"));
    expect(within(screen.getAllByTestId("curate-row")[0]).getByText("需人工確認")).toBeInTheDocument();
    cleanupRender();
    await openPage("/curate", "en", () => screen.findAllByTestId("curate-row"));
    expect(within(screen.getAllByTestId("curate-row")[0]).getByText("Needs manual check")).toBeInTheDocument();
  });

  it("L-09 the Chinese login page keeps its words", async () => {
    installFetch({ "GET /api/auth/me": () => json(401, { detail: "請先登入" }) });
    storeLang("zh-Hant");
    renderApp("/login");
    expect(await screen.findByRole("heading", { name: "市場情資儀表板" })).toBeInTheDocument();
    expect(screen.getByLabelText("帳號")).toBeInTheDocument();
    expect(screen.getByLabelText("密碼")).toBeInTheDocument();
    expect(document.documentElement.lang).toBe("zh-Hant");
  });
});

// ---------- L-13: formats ----------

describe("numbers, dates and money look the same in both languages (L-13)", () => {
  it.each(["en", "zh-Hant"] as const)("L-13 %s: next run 2026-12-07 03:00 and spent US$1.23", async (lang) => {
    await openPage("/settings", lang, () => screen.findByTestId("next-run"));
    expect(screen.getByTestId("next-run").textContent).toContain("2026-12-07 03:00");
    expect(document.body.textContent).toContain("US$1.23");
  });

  it.each(["en", "zh-Hant"] as const)("L-13 %s: the live activity shows the time as hh:mm:ss in Taipei time and the cost as US$0.021", async (lang) => {
    await openPage("/activity", lang, () => screen.findAllByTestId("activity-row"), {
      "GET /api/activity": () => json(200, { items: [row(1, { reason: null, cost_usd: 0.021, created_at: "2026-11-26T14:00:00Z" })], page: 1, page_size: 100, total: 1 }),
    });
    const text = screen.getByTestId("activity-row").textContent ?? "";
    expect(text).toContain("22:00:00");
    expect(text).toContain("US$0.021");
  });

  it("L-13 English mode does not turn a date into a month name", async () => {
    await openPage("/upload", "en", () => screen.findAllByTestId("upload-row"));
    expect(document.body.textContent).toMatch(/2026-12-05 11:04/);
    expect(document.body.textContent).not.toMatch(/Dec(ember)?\s+5/);
  });
});

// ---------- L-15: notice inside another site's frame ----------

describe("embedded in another site (L-15)", () => {
  const HREF = "https://mir.example/curate";

  it("L-15 English chosen: only an English notice, nothing in Chinese, no request", () => {
    const fetchSpy = vi.fn();
    vi.stubGlobal("fetch", fetchSpy);
    storeLang("en");
    render(<FramedNotice href={HREF} />);
    expect(document.body.textContent?.trim().length).toBeGreaterThan(10);
    expect(firstCjkLine(uiText())).toBeNull();
    expect(screen.getByRole("link")).toHaveAttribute("href", HREF);
    expect(fetchSpy).not.toHaveBeenCalled();
  });

  it("L-15 Chinese chosen: the notice is the Chinese text it always was", () => {
    storeLang("zh-Hant");
    render(<FramedNotice href={HREF} />);
    expect(screen.getByText("這個頁面不能嵌入其他網站。")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "在新分頁開啟本網址" })).toBeInTheDocument();
  });

  it.each([[null], ["fr"], [""]])("L-15 nothing valid stored (%j): English", (stored) => {
    storeLang(stored);
    render(<FramedNotice href={HREF} />);
    expect(firstCjkLine(uiText())).toBeNull();
  });

  it("L-15 it needs no provider: it reads localStorage itself (the app is never started in a frame)", () => {
    storeLang("zh-Hant");
    expect(() => render(<FramedNotice href="javascript:alert(1)" />)).not.toThrow();
    expect(screen.queryByRole("link")).toBeNull();
    expect(screen.getByText("這個頁面不能嵌入其他網站。")).toBeInTheDocument();
  });
});
