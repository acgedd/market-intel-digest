import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import App from "../App";
import { ME, installFetch, json } from "../test/fakeFetch";
import { OPTIONS, curation, detail } from "../test/samples";
import { backTarget } from "./ReportDetailPage";

beforeEach(() => {
  vi.spyOn(console, "warn").mockImplementation(() => {});
  vi.spyOn(console, "error").mockImplementation(() => {});
});
afterEach(() => vi.unstubAllGlobals());

describe("backTarget", () => {
  it.each([
    ["/reports", "/reports"],
    ["/reports?category=Competitors&page=2", "/reports?category=Competitors&page=2"],
    ["/reports/12", "/reports/12"],
    ["/curate", "/curate"],
    ["/curate?decision=undecided&relevance=高", "/curate?decision=undecided&relevance=高"],
  ])("accepts %s", (from, expected) => {
    expect(backTarget({ from })).toBe(expected);
  });

  it.each([
    ["//evil.example/curate"],
    ["//evil.example"],
    ["/curatex"],
    ["/reportsx"],
    ["/reports2?x=1"],
    ["/curate/extra"],
    ["https://evil.example/curate"],
    ["curate"],
    ["/activity"],
    [""],
  ])("rejects %s", (from) => {
    expect(backTarget({ from })).toBe("/reports");
  });

  it("falls back to /reports without usable state", () => {
    expect(backTarget(null)).toBe("/reports");
    expect(backTarget(undefined)).toBe("/reports");
    expect(backTarget({})).toBe("/reports");
    expect(backTarget({ from: 5 })).toBe("/reports");
  });
});

function renderFrom(from: string | undefined) {
  installFetch({
    "GET /api/auth/me": () => json(200, ME),
    "GET /api/reports/filters": () => json(200, OPTIONS),
    "GET /api/reports/1": () => json(200, detail(1)),
    "GET /api/reports/1/curation": () => json(200, { curation: curation(1), history: [] }),
  });
  return render(
    <MemoryRouter initialEntries={[{ pathname: "/reports/1", state: from === undefined ? null : { from } }]}>
      <App />
    </MemoryRouter>,
  );
}

describe("ReportDetailPage back link", () => {
  it("goes back to the curate list with its filters and says so", async () => {
    renderFrom("/curate?decision=undecided&page=3");
    const link = await screen.findByRole("link", { name: "← 回到挑選與歸類" });
    expect(link).toHaveAttribute("href", "/curate?decision=undecided&page=3");
    expect(screen.queryByRole("link", { name: "← 回到報告清單" })).toBeNull();
  });

  it("still goes back to the report list", async () => {
    renderFrom("/reports?category=Competitors");
    const link = await screen.findByRole("link", { name: "← 回到報告清單" });
    expect(link).toHaveAttribute("href", "/reports?category=Competitors");
  });

  it.each(["//evil.example/curate", "/curatex", "https://evil.example"])("ignores %s and goes to /reports", async (from) => {
    renderFrom(from);
    const link = await screen.findByRole("link", { name: "← 回到報告清單" });
    expect(link).toHaveAttribute("href", "/reports");
  });

  it("without state goes to /reports", async () => {
    renderFrom(undefined);
    expect(await screen.findByRole("link", { name: "← 回到報告清單" })).toHaveAttribute("href", "/reports");
  });
});
