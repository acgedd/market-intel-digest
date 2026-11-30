import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { ManualMark } from "./ManualMark";

describe("ManualMark", () => {
  it("says 人工 and keeps the automatic value in the title", () => {
    render(<ManualMark auto="Competitors" />);
    expect(screen.getByText("人工")).toHaveAttribute("title", "自動值：Competitors");
  });

  it("says 無 when there is no automatic value", () => {
    render(<ManualMark auto={null} />);
    expect(screen.getByText("人工")).toHaveAttribute("title", "自動值：無");
  });
});
