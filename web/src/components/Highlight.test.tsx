import { render } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { safeExternalUrl } from "../lib/safeUrl";
import { Highlight, splitHighlight } from "./Highlight";

describe("splitHighlight", () => {
  it("number not found: one plain piece", () => {
    expect(splitHighlight("沒有數字", "12.5")).toEqual([{ text: "沒有數字", hit: false }]);
  });

  it("one and several occurrences", () => {
    expect(splitHighlight("規模 12.5 億", "12.5")).toEqual([
      { text: "規模 ", hit: false },
      { text: "12.5", hit: true },
      { text: " 億", hit: false },
    ]);
    expect(splitHighlight("8%與8%", "8%").filter((p) => p.hit)).toHaveLength(2);
  });

  it("falls back to the numeric core when the full text is not in the sentence", () => {
    const pieces = splitHighlight("市場達 12.5 billion", "12.5 億美元");
    expect(pieces.filter((p) => p.hit).map((p) => p.text)).toEqual(["12.5"]);
  });

  it("special characters are plain text, never HTML", () => {
    const text = "<script>alert(1)</script> 成本 $5 (估計)";
    const { container } = render(<Highlight text={text} needle="$5" />);
    expect(container.querySelector("script")).toBeNull();
    expect(container.textContent).toBe(text);
    expect(container.querySelector("mark")?.textContent).toBe("$5");
  });
});

describe("safeExternalUrl", () => {
  it("only http and https become links", () => {
    expect(safeExternalUrl("https://example.com/a?b=1")).toBe("https://example.com/a?b=1");
    expect(safeExternalUrl("http://example.com")).toBe("http://example.com/");
    expect(safeExternalUrl("javascript:alert(1)")).toBeNull();
    expect(safeExternalUrl("data:text/html,hi")).toBeNull();
    expect(safeExternalUrl("not a url")).toBeNull();
    expect(safeExternalUrl("")).toBeNull();
    expect(safeExternalUrl(null)).toBeNull();
  });
});
