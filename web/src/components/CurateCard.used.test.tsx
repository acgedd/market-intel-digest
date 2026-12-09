import { render, screen, within } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { storeLang } from "../test/i18nKit";
import { curationItem } from "../test/samples";
import type { CurationListItem } from "../lib/types";
import { CHIP } from "../lib/ui";
import { CurateCard } from "./CurateCard";

/**
 * 「已用於電子報」 on the curate card (docs/features/newsletter_used.feature NU-16, NU-18): a report that was used in a
 * newsletter has a plain grey label 「已用於 MM/DD 電子報」 in the tag row of the upper part, and nothing to press.
 * The field is `newsletter_used: { date: "YYYY-MM-DD" } | null` on the list item (docs/planning/newsletter_used_plan.md 4.2).
 */

beforeEach(() => {
  vi.spyOn(console, "warn").mockImplementation(() => {});
  vi.spyOn(console, "error").mockImplementation(() => {});
});

type WithUse = CurationListItem & { newsletter_used?: { date: string } | null };

function renderCard(item: WithUse) {
  render(
    <MemoryRouter>
      <CurateCard
        item={item}
        from="/curate"
        note={null}
        onSaved={() => {}}
        onLateSaved={() => {}}
        onError={() => {}}
        onSaveStart={() => {}}
        onSaveEnd={() => {}}
      />
    </MemoryRouter>,
  );
  return screen.getByTestId("curate-row");
}

const used = (date: string, change: Partial<CurationListItem> = {}): WithUse =>
  ({ ...curationItem(1, { title: "Used report", relevance_level: "高", ...change }), newsletter_used: { date } }) as WithUse;

describe("CurateCard: 已用於電子報 label", () => {
  it("NU-16 the card shows 「已用於 12/08 電子報」", () => {
    const card = renderCard(used("2026-12-08"));
    expect(within(card).getByText("已用於 12/08 電子報")).toBeInTheDocument();
  });

  it("NU-16 the label is a plain grey block like the 分類 label: the CHIP class, no border", () => {
    const card = renderCard(used("2026-12-08"));
    const chip = within(card).getByText("已用於 12/08 電子報");
    for (const name of CHIP.split(" ")) expect(chip).toHaveClass(name);
    expect(chip.className).not.toMatch(/\bborder/);
    expect(chip.className).not.toMatch(/\b(?:bg|text)-(?:sage|sand|danger|warn)/); // not sage, sand, red or orange
  });

  it("NU-16 the label is in the tag row of the upper part above the line with the readers", () => {
    const card = renderCard(used("2026-12-08"));
    const chip = within(card).getByText("已用於 12/08 電子報");
    const readers = within(card).getByTestId("reader-scores");
    expect(Boolean(chip.compareDocumentPosition(readers) & Node.DOCUMENT_POSITION_FOLLOWING)).toBe(true);
    expect(chip.closest(".border-t")).toBeNull(); // not in the lower part
  });

  it("NU-16 there is no 加回 button on the card; the only button names are the decision and the folders", () => {
    const card = renderCard(used("2026-12-08"));
    expect(within(card).queryByRole("button", { name: /加回|Add back/ })).toBeNull();
    expect(within(card).getAllByRole("link")).toHaveLength(1); // the title only
  });

  it.each([
    ["no field at all (an older backend)", curationItem(1, { title: "Plain report" })],
    ["null", { ...curationItem(1, { title: "Plain report" }), newsletter_used: null }],
  ])("NU-16 a report that was not used has no label: %s", (_name, item) => {
    const card = renderCard(item as WithUse);
    expect(card.textContent).not.toMatch(/已用於/);
    expect(card.textContent).not.toMatch(/Used in the/);
  });

  it("NU-16 the card still shows the other labels next to it (none replaced)", () => {
    const card = renderCard(used("2026-12-08", { needs_review: true, snippet_only: true, newsletter_eligible: true }));
    expect(within(card).getByText("已用於 12/08 電子報")).toBeInTheDocument();
    expect(card.querySelector('[data-badge="needs_review"]')).not.toBeNull();
    expect(card.querySelector('[data-badge="snippet_only"]')).not.toBeNull();
    expect(card.querySelector('[data-badge="eligible"]')).not.toBeNull();
  });

  it.each([
    ["2026-01-05", "已用於 01/05 電子報"],
    ["2026-12-31", "已用於 12/31 電子報"],
    ["2027-03-09", "已用於 03/09 電子報"],
  ])("NU-18 the date %s is written MM/DD: %s", (date, text) => {
    const card = renderCard(used(date));
    expect(within(card).getByText(text)).toBeInTheDocument();
  });

  it("NU-18 in English the label is 「Used in the 12/08 newsletter」", () => {
    storeLang("en");
    const card = renderCard(used("2026-12-08", { title: "Used report" }));
    expect(within(card).getByText("Used in the 12/08 newsletter")).toBeInTheDocument();
    expect(card.textContent).not.toMatch(/已用於/);
  });
});
