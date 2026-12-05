import type { ReactNode } from "react";
import type { Block, Inline } from "../lib/newsletterMarkdown";
import { safeExternalUrl } from "../lib/safeUrl";
import { LINK } from "../lib/ui";

/**
 * Draws the parsed newsletter as React elements. Text is always a text node (React escapes it), so pasted
 * HTML shows up as words. Links are re-checked with safeExternalUrl before they become <a>.
 */

function renderInline(inl: Inline[]): ReactNode[] {
  return inl.map((n, i) => {
    if (n.t === "strong") return <strong key={i}>{n.v}</strong>;
    if (n.t === "link") {
      const href = safeExternalUrl(n.href);
      if (!href) return <span key={i}>{n.text}</span>;
      return (
        <a key={i} href={href} target="_blank" rel="noopener noreferrer" className={LINK}>
          {n.text}
        </a>
      );
    }
    return <span key={i}>{n.v}</span>;
  });
}

const HEADING_CLASS = {
  1: "mt-2 mb-3 text-xl font-semibold",
  2: "mt-5 mb-2 border-b border-line pb-1 text-lg font-semibold",
  3: "mt-4 mb-1 text-base font-semibold",
} as const;

export function NewsletterPreview({ blocks }: { blocks: Block[] }) {
  return (
    <div className="space-y-3 text-sm leading-[1.7] text-fg" data-testid="newsletter-preview">
      {blocks.map((b, i) => {
        if (b.t === "h") {
          const Tag = `h${b.level}` as "h1" | "h2" | "h3";
          return (
            <Tag key={i} className={HEADING_CLASS[b.level]}>
              {renderInline(b.inl)}
            </Tag>
          );
        }
        if (b.t === "ul") {
          return (
            <ul key={i} className="list-disc space-y-1 pl-5">
              {b.items.map((item, j) => (
                <li key={j}>{renderInline(item)}</li>
              ))}
            </ul>
          );
        }
        return (
          <p key={i} className="whitespace-pre-line">
            {renderInline(b.inl)}
          </p>
        );
      })}
    </div>
  );
}
