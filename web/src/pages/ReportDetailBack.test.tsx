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
    ["/curate", "/curate"],
    ["/curate?decision=undecided&relevance=高", "/curate?decision=undecided&relevance=高"],
  ])("accepts %s", (from, expected) => {
    expect(backTarget({ from })).toBe(expected);
  });

  it.each([
    ["/reports"],
    ["/reports?category=Competitors&page=2"],
    ["/reports/12"],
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
    expect(backTarget({ from })).toBe("/curate");
  });

  it("falls back to /curate without usable state", () => {
    expect(backTarget(null)).toBe("/curate");
    expect(backTarget(undefined)).toBe("/curate");
    expect(backTarget({})).toBe("/curate");
    expect(backTarget({ from: 5 })).toBe("/curate");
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

  it("an old /reports address in the state goes to /curate (the report list page is gone)", async () => {
    renderFrom("/reports?category=Competitors");
    const link = await screen.findByRole("link", { name: "← 回到挑選與歸類" });
    expect(link).toHaveAttribute("href", "/curate");
  });

  it.each(["//evil.example/curate", "/curatex", "https://evil.example"])("ignores %s and goes to /curate", async (from) => {
    renderFrom(from);
    const link = await screen.findByRole("link", { name: "← 回到挑選與歸類" });
    expect(link).toHaveAttribute("href", "/curate");
  });

  it("without state goes to /curate", async () => {
    renderFrom(undefined);
    expect(await screen.findByRole("link", { name: "← 回到挑選與歸類" })).toHaveAttribute("href", "/curate");
  });
});
