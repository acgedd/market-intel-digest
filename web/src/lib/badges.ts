import type { MessageKey } from "./i18n";
import { isLowRelevance } from "./reportFilters";
import type { Curation, ReportListItem } from "./types";

export type BadgeTone = "red" | "orange" | "gray" | "blue" | "green";

export interface Badge {
  key: string;
  /** Catalog key of the text; the component translates it (so a language switch changes it at once). */
  labelKey: MessageKey;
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
  if (r.needs_review) out.push({ key: "needs_review", labelKey: "badge.needs_review", tone: "red" });
  if (r.snippet_only) out.push({ key: "snippet_only", labelKey: "badge.snippet_only", tone: "orange" });
  if (r.duplicate_of !== null && r.duplicate_of !== undefined) {
    out.push({ key: "duplicate", labelKey: "badge.duplicate", tone: "gray" });
  }
  if (r.content_insufficient) out.push({ key: "insufficient", labelKey: "badge.insufficient", tone: "gray" });
  if (r.status === "excluded") out.push({ key: "excluded", labelKey: "badge.excluded", tone: "gray" });
  if (r.summary_pending) out.push({ key: "pending", labelKey: "badge.pending", tone: "blue" });
  if (r.newsletter_eligible) out.push({ key: "eligible", labelKey: "badge.eligible", tone: "green" });
  return out;
}

/** The labels of the curation page: the ordinary ones plus "purchased report, internal use only" for internal-only reports. */
export function curationBadges(r: Flags & { curation: Pick<Curation, "internal_only"> }): Badge[] {
  const out = reportBadges(r);
  if (r.curation.internal_only) out.push({ key: "internal_only", labelKey: "badge.internal_only", tone: "orange" });
  return out;
}

/** Extra labels for an uploaded (internally purchased) report: D3 (AI judged it low but it was still processed) and D14. */
export function uploadBadges(
  r: Pick<ReportListItem, "source_type" | "relevance_level">,
  options: { internalLabel: boolean },
): Badge[] {
  if (r.source_type !== "upload") return [];
  const out: Badge[] = [];
  if (isLowRelevance(r.relevance_level)) out.push({ key: "low_relevance", labelKey: "badge.ai_low_relevance", tone: "gray" });
  if (options.internalLabel) out.push({ key: "internal_only", labelKey: "badge.internal_only", tone: "orange" });
  return out;
}
