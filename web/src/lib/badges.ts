import type { Curation, ReportListItem } from "./types";

export type BadgeTone = "red" | "orange" | "gray" | "blue" | "green";

export interface Badge {
  key: string;
  label: string;
  tone: BadgeTone;
}

type Flags = Pick<
  ReportListItem,
  | "needs_review"
  | "snippet_only"
  | "duplicate_of"
  | "content_insufficient"
  | "status"
  | "summary_pending"
  | "newsletter_eligible"
>;

/** Status labels shared by the list and the detail page (plan 1.3). Always text, never colour only. */
export function reportBadges(r: Flags): Badge[] {
  const out: Badge[] = [];
  if (r.needs_review) out.push({ key: "needs_review", label: "需人工確認", tone: "red" });
  if (r.snippet_only) out.push({ key: "snippet_only", label: "僅依搜尋摘要", tone: "orange" });
  if (r.duplicate_of !== null && r.duplicate_of !== undefined) {
    out.push({ key: "duplicate", label: "近似重複", tone: "gray" });
  }
  if (r.content_insufficient) out.push({ key: "insufficient", label: "內容不足", tone: "gray" });
  if (r.status === "excluded") out.push({ key: "excluded", label: "已排除", tone: "gray" });
  if (r.summary_pending) out.push({ key: "pending", label: "待摘要", tone: "blue" });
  if (r.newsletter_eligible) out.push({ key: "eligible", label: "可用於電子報", tone: "green" });
  return out;
}

/** The labels of the curation page: the ordinary ones plus 「內部購買，僅限內部使用」 for internal-only reports. */
export function curationBadges(r: Flags & { curation: Pick<Curation, "internal_only"> }): Badge[] {
  const out = reportBadges(r);
  if (r.curation.internal_only) out.push({ key: "internal_only", label: "內部購買，僅限內部使用", tone: "orange" });
  return out;
}

/** Extra labels for an uploaded (internally purchased) report: D3 (AI judged it low but it was still processed) and D14. */
export function uploadBadges(
  r: Pick<ReportListItem, "source_type" | "relevance_level">,
  options: { internalLabel: boolean },
): Badge[] {
  if (r.source_type !== "upload") return [];
  const out: Badge[] = [];
  if (r.relevance_level === "低") out.push({ key: "low_relevance", label: "AI 判斷相關度低", tone: "gray" });
  if (options.internalLabel) out.push({ key: "internal_only", label: "內部購買，僅限內部使用", tone: "orange" });
  return out;
}
