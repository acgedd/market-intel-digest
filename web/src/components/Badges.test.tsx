import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { reportBadges } from "../lib/badges";
import { Badges, RelevanceTag } from "./Badges";

const NONE = {
  needs_review: false,
  snippet_only: false,
  duplicate_of: null,
  content_insufficient: false,
  status: "summarized",
  summary_pending: false,
  newsletter_eligible: false,
};

function badge(flags: Partial<typeof NONE>, label: string) {
  render(<Badges badges={reportBadges({ ...NONE, ...flags })} />);
  return screen.getByText(label);
}

describe("UC-13 status labels use the theme colours", () => {
  it("UC-13 需人工確認 is the danger label", () => {
    const el = badge({ needs_review: true }, "需人工確認");
    expect(el).toHaveClass("text-danger");
    expect(el).toHaveClass("bg-danger-base/16");
  });

  it("UC-13 僅依搜尋摘要 is the warn label", () => {
    const el = badge({ snippet_only: true }, "僅依搜尋摘要");
    expect(el).toHaveClass("text-warn");
    expect(el).toHaveClass("bg-warn-base/16");
  });

  it("UC-13 待摘要 and 可用於電子報 are plain grey chips (no blue, no green)", () => {
    for (const [flags, label] of [
      [{ summary_pending: true }, "待摘要"],
      [{ newsletter_eligible: true }, "可用於電子報"],
    ] as const) {
      const { unmount } = render(<Badges badges={reportBadges({ ...NONE, ...flags })} />);
      const el = screen.getByText(label);
      expect(el).toHaveClass("bg-chip");
      expect(el).toHaveClass("text-fg");
      expect(el.className).not.toMatch(/sage|sand|sky|emerald|green|blue/);
      unmount();
    }
  });

  it("UC-13 labels have no border", () => {
    const el = badge({ needs_review: true }, "需人工確認");
    expect(el.className).not.toMatch(/\bborder(-|\b)/);
  });

  it("UC-13 relevance 高 is sage, 中 is sand, the others are plain grey", () => {
    const { rerender } = render(<RelevanceTag level="高" />);
    expect(screen.getByText("高")).toHaveClass("text-sage");
    expect(screen.getByText("高")).toHaveClass("bg-sage/14");
    rerender(<RelevanceTag level="中" />);
    expect(screen.getByText("中")).toHaveClass("text-sand");
    expect(screen.getByText("中")).toHaveClass("bg-sand/14");
    for (const level of ["低", "無關", null]) {
      rerender(<RelevanceTag level={level} />);
      const el = screen.getByText(level ?? "未篩選");
      expect(el).toHaveClass("bg-chip");
      expect(el.className).not.toMatch(/sage|sand/);
    }
  });
});
