/**
 * The downloaded newsletter file is newsletter content, not interface (i18n D5): its texts do not follow the interface
 * language. They live here, outside the pages, because a page may hold no Chinese of its own (L-12).
 */

/** The <title> of the downloaded HTML file: 「研發（R&D）電子報（2026-12-01）」. */
export function htmlDocumentTitle(readerTitle: string, issueDate: string): string {
  return `${readerTitle}電子報（${issueDate}）`;
}
