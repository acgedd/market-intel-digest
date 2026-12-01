import { describe, expect, it } from "vitest";
import { parseNewsletter, toHtmlDocument, toHtmlFragment } from "./newsletterMarkdown";

const SAMPLE = `# 業務電子報（2026-12-01）

給誰：業務

## 本期重點

- 第一點 **重點**
- 第二點

## 推薦報告

### 報告 A

發布單位：example.com｜發布日期：2026-11-30

標示：僅依搜尋摘要、僅限內部使用

**為什麼要看：**因為重要

摘要一行
摘要第二行

[原文連結](https://example.com/a?x=1&y=2)
`;

describe("parseNewsletter", () => {
  it("parses headings, lists, paragraphs, bold and links", () => {
    const blocks = parseNewsletter(SAMPLE);
    expect(blocks[0]).toEqual({ t: "h", level: 1, inl: [{ t: "text", v: "業務電子報（2026-12-01）" }] });
    expect(blocks[1]).toEqual({ t: "p", inl: [{ t: "text", v: "給誰：業務" }] });
    expect(blocks[2]).toMatchObject({ t: "h", level: 2 });
    expect(blocks[3]).toEqual({
      t: "ul",
      items: [
        [
          { t: "text", v: "第一點 " },
          { t: "strong", v: "重點" },
        ],
        [{ t: "text", v: "第二點" }],
      ],
    });
    expect(blocks[4]).toMatchObject({ t: "h", level: 2 });
    expect(blocks[5]).toMatchObject({ t: "h", level: 3 });
    const why = blocks.find((b) => b.t === "p" && b.inl[0]?.t === "strong");
    expect(why).toEqual({
      t: "p",
      inl: [
        { t: "strong", v: "為什麼要看：" },
        { t: "text", v: "因為重要" },
      ],
    });
    const last = blocks[blocks.length - 1];
    expect(last).toEqual({
      t: "p",
      inl: [{ t: "link", text: "原文連結", href: "https://example.com/a?x=1&y=2" }],
    });
  });

  it("returns no blocks for empty text", () => {
    expect(parseNewsletter("")).toEqual([]);
    expect(parseNewsletter("\n\n  \n")).toEqual([]);
  });

  it("keeps consecutive lines of one paragraph together", () => {
    const blocks = parseNewsletter("line one\nline two");
    expect(blocks).toEqual([{ t: "p", inl: [{ t: "text", v: "line one\nline two" }] }]);
  });

  it("accepts Windows line endings", () => {
    const blocks = parseNewsletter("# T\r\n\r\n- a\r\n- b\r\n");
    expect(blocks).toHaveLength(2);
    expect(blocks[1]).toEqual({ t: "ul", items: [[{ t: "text", v: "a" }], [{ t: "text", v: "b" }]] });
  });

  it("turns a javascript: link into plain text", () => {
    const blocks = parseNewsletter("[x](javascript:alert(1))");
    expect(blocks).toEqual([{ t: "p", inl: [{ t: "text", v: "x" }] }]);
    const html = toHtmlFragment(blocks);
    expect(html).not.toContain("href");
    expect(html).not.toContain("<a");
  });

  it("turns data:, relative and mixed-case script links into plain text, too", () => {
    for (const bad of ["data:text/html,hi", "/reports/1", "vbscript:x", "JaVaScRiPt:alert(1)"]) {
      const blocks = parseNewsletter(`[t](${bad})`);
      expect(blocks).toEqual([{ t: "p", inl: [{ t: "text", v: "t" }] }]);
    }
  });
});

describe("toHtmlFragment", () => {
  it("escapes pasted HTML so it stays text", () => {
    const html = toHtmlFragment(
      parseNewsletter(`<script>alert(1)</script> "q" & <b>x</b>\n\n- <img src=x onerror=alert(1)>`),
    );
    expect(html).not.toContain("<script>");
    expect(html).not.toContain("<b>");
    expect(html).not.toContain("<img");
    expect(html).toContain("&lt;script&gt;alert(1)&lt;/script&gt;");
    expect(html).toContain("&quot;q&quot;");
    expect(html).toContain("&amp;");
  });

  it("escapes link text, quotes inside the address, and adds safe link attributes", () => {
    const html = toHtmlFragment(parseNewsletter(`[<i>a</i>](https://example.com/?a="b"&c=<d>)`));
    expect(html).toContain('target="_blank"');
    expect(html).toContain('rel="noopener noreferrer"');
    expect(html).toContain("&lt;i&gt;a&lt;/i&gt;");
    expect(html).not.toContain("<i>");
    const href = /href="([^"]*)"/.exec(html)?.[1] ?? "";
    expect(href).not.toContain('"');
    expect(href).not.toContain("<");
  });

  it("renders headings, lists, bold and paragraphs", () => {
    const html = toHtmlFragment(parseNewsletter(SAMPLE));
    expect(html).toContain("<h1>");
    expect(html).toContain("<h2>");
    expect(html).toContain("<h3>");
    expect(html).toContain("<ul>");
    expect(html).toContain("<li>");
    expect(html).toContain("<strong>重點</strong>");
    expect(html).toContain("<p>");
    expect(html).toContain("https://example.com/a?x=1&amp;y=2");
  });
});

describe("toHtmlDocument", () => {
  it("wraps the fragment with charset, title (escaped) and inline styles", () => {
    const doc = toHtmlDocument(parseNewsletter("# hi"), "A <b> & title");
    expect(doc).toContain("<!doctype html>");
    expect(doc).toContain('<meta charset="utf-8">');
    expect(doc).toContain("<title>A &lt;b&gt; &amp; title</title>");
    expect(doc).toContain("<style>");
    expect(doc).toContain("<h1>");
  });
});
