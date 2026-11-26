import type { ReportListItem } from "./types";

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
