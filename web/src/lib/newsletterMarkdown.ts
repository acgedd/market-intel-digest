import { safeExternalUrl } from "./safeUrl";

/**
 * A tiny reader for the newsletter Markdown subset (see `newsletter.render_markdown` in the backend):
 * `#`/`##`/`###` headings, `- ` lists, `**bold**`, `[text](url)` and blank-line paragraphs.
 * Everything else is plain text. The text is never treated as HTML: the preview draws React elements and
 * the HTML output escapes every character that matters. Only http(s) links stay links.
 */

export type Inline =
  | { t: "text"; v: string }
  | { t: "strong"; v: string }
  | { t: "link"; text: string; href: string };

export type Block =
  | { t: "h"; level: 1 | 2 | 3; inl: Inline[] }
  | { t: "p"; inl: Inline[] }
  | { t: "ul"; items: Inline[][] };

// **bold** or [text](url); the url may hold one level of balanced parentheses, e.g. javascript:alert(1).
// The lengths are bounded so a long run of "[" without "]" cannot make the scan quadratic.
const INLINE = /\*\*([^*]+)\*\*|\[([^\]\n]{0,300})\]\(((?:[^()\s]|\([^()\s]{0,500}\)){0,2000})\)/g;

function pushText(out: Inline[], v: string): void {
  if (!v) return;
  const last = out[out.length - 1];
  if (last && last.t === "text") last.v += v;
  else out.push({ t: "text", v });
}

function parseInline(s: string): Inline[] {
  const out: Inline[] = [];
  let pos = 0;
  for (const m of s.matchAll(INLINE)) {
    const start = m.index ?? 0;
    pushText(out, s.slice(pos, start));
    if (m[1] !== undefined) {
      out.push({ t: "strong", v: m[1] });
    } else {
      const href = safeExternalUrl(m[3]);
      if (href) out.push({ t: "link", text: m[2], href });
      else pushText(out, m[2]); // unsafe address: keep only the visible words
    }
    pos = start + m[0].length;
  }
  pushText(out, s.slice(pos));
  return out;
}

const HEADING = /^(#{1,3}) (.*)$/;
const ITEM = /^- (.*)$/;

export function parseNewsletter(md: string): Block[] {
  const blocks: Block[] = [];
  let para: string[] = [];
  let list: Inline[][] | null = null;

  const flushPara = () => {
    if (para.length) blocks.push({ t: "p", inl: parseInline(para.join("\n")) });
    para = [];
  };
  const flushList = () => {
    if (list) blocks.push({ t: "ul", items: list });
    list = null;
  };

  for (const line of md.split(/\r\n|\r|\n/)) {
    if (line.trim() === "") {
      flushPara();
      flushList();
      continue;
    }
    const h = HEADING.exec(line);
    if (h) {
      flushPara();
      flushList();
      blocks.push({ t: "h", level: h[1].length as 1 | 2 | 3, inl: parseInline(h[2].trim()) });
      continue;
    }
    const li = ITEM.exec(line);
    if (li) {
      flushPara();
      (list ??= []).push(parseInline(li[1]));
      continue;
    }
    flushList();
    para.push(line);
  }
  flushPara();
  flushList();
  return blocks;
}

function esc(s: string): string {
  return s
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

/** Escape, and keep line breaks: pasted into an email the lines must not run together (no CSS there). */
function escBr(s: string): string {
  return esc(s).replace(/\r\n|\r|\n/g, "<br>");
}

function inlineHtml(inl: Inline[]): string {
  return inl
    .map((n) => {
      if (n.t === "strong") return `<strong>${escBr(n.v)}</strong>`;
      if (n.t === "link") {
        // Checked again here, so a hand-built block cannot smuggle in javascript:.
        const href = safeExternalUrl(n.href);
        if (!href) return escBr(n.text);
        return `<a href="${esc(href)}" target="_blank" rel="noopener noreferrer">${escBr(n.text)}</a>`;
      }
      return escBr(n.v);
    })
    .join("");
}

export function toHtmlFragment(blocks: Block[]): string {
  return blocks
    .map((b) => {
      if (b.t === "h") return `<h${b.level}>${inlineHtml(b.inl)}</h${b.level}>`;
      if (b.t === "ul") return `<ul>${b.items.map((i) => `<li>${inlineHtml(i)}</li>`).join("")}</ul>`;
      return `<p>${inlineHtml(b.inl)}</p>`;
    })
    .join("\n");
}

const DOCUMENT_STYLE =
  "body{font-family:-apple-system,'Segoe UI','Noto Sans TC','PingFang TC','Microsoft JhengHei',sans-serif;" +
  "line-height:1.7;color:#1f2937;max-width:720px;margin:24px auto;padding:0 16px}" +
  "h1{font-size:1.6em}h2{font-size:1.3em;border-bottom:1px solid #e5e7eb;padding-bottom:4px}" +
  "h3{font-size:1.1em}a{color:#1d4ed8}p,li{margin:.5em 0;white-space:pre-line}";

export function toHtmlDocument(blocks: Block[], title: string): string {
  return (
    `<!doctype html>\n<html lang="zh-Hant">\n<head>\n<meta charset="utf-8">\n` +
    `<meta name="viewport" content="width=device-width, initial-scale=1">\n` +
    `<title>${esc(title)}</title>\n<style>${DOCUMENT_STYLE}</style>\n</head>\n<body>\n` +
    `${toHtmlFragment(blocks)}\n</body>\n</html>\n`
  );
}
