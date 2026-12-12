import type { Curation, CurationListItem } from "../lib/types";
import { curation, curationItem } from "./samples";

/**
 * Sample data of full_report.feature part A (FR-xx). The shape is the one the backend contract fixes
 * (tests/test_full_report_a.py): `curation.content_type` and `curation.report_access` are {value, auto, user} like
 * `category`, and every list item also has top-level `content_type` and `report_access` (the effective values).
 * Written as plain objects so these tests run before the application types know the new fields.
 */

export interface Field {
  value: string | null;
  auto: string | null;
  user: string | null;
}

export const field = (value: string | null, auto: string | null = value, user: string | null = null): Field => ({
  value,
  auto,
  user,
});

export const NO_FIELD: Field = field(null, null, null);

export const TYPE_VALUES = ["full_report", "news", "short_article"] as const;
export const ACCESS_VALUES = ["free", "form_required", "paid", "failed", "unknown"] as const;

export const TYPE_LABEL = { full_report: "Full Report", news: "News", short_article: "Short Article" } as const;
export const ACCESS_LABEL_ZH = {
  free: "免費下載",
  form_required: "需提供個人資料",
  paid: "需付費",
  failed: "取得失敗",
  unknown: "未確認",
} as const;
export const ACCESS_LABEL_EN = {
  free: "Free download",
  form_required: "Personal data required",
  paid: "Paid",
  failed: "Retrieval failed",
  unknown: "Not checked",
} as const;

interface Parts {
  content_type?: Field;
  report_access?: Field;
}

/** A curation state with the two new fields (default: not judged, no access). */
export function frCuration(id: number, change: Parts & Partial<Curation> = {}): Curation {
  return {
    ...curation(id),
    content_type: NO_FIELD,
    report_access: NO_FIELD,
    ...change,
  } as unknown as Curation;
}

/** Effective type `kind` from the automatic classification: access is "unknown" when nothing else is said. */
export function typed(id: number, kind: string | null, access?: Field | string | null): Curation {
  const accessField: Field =
    kind !== "full_report"
      ? NO_FIELD
      : typeof access === "string"
        ? field(access, null, null)
        : (access ?? field("unknown", null, null));
  return frCuration(id, { content_type: field(kind), report_access: accessField });
}

/** A list item (curation page) with the effective type and access. */
export function frItem(id: number, kind: string | null, access: string | null = null, change: Partial<CurationListItem> = {}): CurationListItem {
  const state = typed(id, kind, access);
  return curationItem(id, {
    curation: state,
    content_type: kind,
    report_access: kind === "full_report" ? (access ?? "unknown") : null,
    ...change,
  } as unknown as Partial<CurationListItem>);
}
