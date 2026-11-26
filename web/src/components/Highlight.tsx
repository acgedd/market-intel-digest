export interface Piece {
  text: string;
  hit: boolean;
}

/** The numeric core of "12.5 億美元" is "12.5", used when the whole text is not in the sentence. */
function numericCore(needle: string): string | null {
  const m = needle.match(/\d[\d.,]*%?/);
  return m ? m[0] : null;
}

/**
 * Split `text` into plain pieces and pieces equal to `needle` (every occurrence).
 * Plain string search, never HTML: "<script>" stays the text "<script>".
 */
export function splitHighlight(text: string, needle: string): Piece[] {
  const candidates = [needle.trim(), numericCore(needle)].filter((c): c is string => !!c);
  const target = candidates.find((c) => text.includes(c));
  if (!target) return [{ text, hit: false }];
  const pieces: Piece[] = [];
  let at = 0;
  for (;;) {
    const found = text.indexOf(target, at);
    if (found < 0) break;
    if (found > at) pieces.push({ text: text.slice(at, found), hit: false });
    pieces.push({ text: target, hit: true });
    at = found + target.length;
  }
  if (at < text.length) pieces.push({ text: text.slice(at), hit: false });
  return pieces;
}

export function Highlight({ text, needle }: { text: string; needle: string }) {
  return (
    <>
      {splitHighlight(text, needle).map((p, i) =>
        p.hit ? (
          <mark key={i} className="rounded bg-yellow-200 px-0.5 text-slate-900">
            {p.text}
          </mark>
        ) : (
          <span key={i}>{p.text}</span>
        ),
      )}
    </>
  );
}
