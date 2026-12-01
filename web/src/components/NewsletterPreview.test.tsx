import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { parseNewsletter } from "../lib/newsletterMarkdown";
import type { Block } from "../lib/newsletterMarkdown";
import { NewsletterPreview } from "./NewsletterPreview";

describe("NewsletterPreview", () => {
  it("renders headings, list items, bold and a safe external link", () => {
    const blocks = parseNewsletter("# Title\n\n- **bold** item\n\n[原文連結](https://example.com/a)");
    const { container } = render(<NewsletterPreview blocks={blocks} />);
    expect(screen.getByRole("heading", { level: 1, name: "Title" })).toBeInTheDocument();
    expect(screen.getByRole("listitem")).toHaveTextContent("bold item");
    expect(container.querySelector("strong")).toHaveTextContent("bold");
    const link = screen.getByRole("link", { name: "原文連結" });
    expect(link).toHaveAttribute("href", "https://example.com/a");
    expect(link).toHaveAttribute("target", "_blank");
    expect(link).toHaveAttribute("rel", "noopener noreferrer");
  });

  it("shows pasted HTML as text, not as elements", () => {
    const blocks = parseNewsletter("<b>bold?</b> <script>alert(1)</script>");
    const { container } = render(<NewsletterPreview blocks={blocks} />);
    expect(screen.getByText(/<b>bold\?<\/b>/)).toBeInTheDocument();
    expect(container.querySelector("b")).toBeNull();
    expect(container.querySelector("script")).toBeNull();
  });

  it("has no link for a javascript: address", () => {
    const blocks = parseNewsletter("[x](javascript:alert(1))");
    const { container } = render(<NewsletterPreview blocks={blocks} />);
    expect(container.querySelector("a")).toBeNull();
    expect(container).toHaveTextContent("x");
  });

  it("does not trust a hand-built block with an unsafe href", () => {
    const blocks: Block[] = [{ t: "p", inl: [{ t: "link", text: "evil", href: "javascript:alert(1)" }] }];
    const { container } = render(<NewsletterPreview blocks={blocks} />);
    expect(container.querySelector("a")).toBeNull();
    expect(container).toHaveTextContent("evil");
  });
});
