import type {
  Curation,
  CurationListItem,
  CurationPage,
  FilterOptions,
  ReportDetail,
  ReportListItem,
  ReportPage,
} from "../lib/types";

export function listItem(id: number, change: Partial<ReportListItem> = {}): ReportListItem {
  return {
    id,
    title: `報告 ${id}`,
    url: `https://example.com/${id}`,
    source_domain: "example.com",
    published_at: "2026-10-01",
    found_at: "2026-11-20T02:00:00Z",
    keyword_id: "MT-08",
    topic_ids: ["MT-08"],
    relevance_level: "高",
    report_type: "研究報告",
    primary_reader: "PM",
    library: "Public source",
    category: "Competitors",
    subcategory: null,
    summary_preview: "摘要開頭",
    snippet_only: false,
    needs_review: false,
    summary_pending: false,
    duplicate_of: null,
    content_insufficient: false,
    status: "summarized",
    newsletter_eligible: true,
    ...change,
  };
}

export function page(items: ReportListItem[], total = items.length, pageNo = 1): ReportPage {
  return { items, page: pageNo, page_size: 20, total };
}

export const OPTIONS: FilterOptions = {
  topics: [
    { id: "MT-08", name_zh: "工業交換器市場" },
    { id: "CP-02", name_zh: null },
  ],
  sources: [{ domain: "example.com", count: 3 }],
  categories: ["Market Trend", "Competitors", "Technology", "Exhibition"],
  readers: ["業務", "研發", "PM", "主管"],
  relevance_levels: ["高", "中", "低", "無關"],
  warning: null,
};

export function detail(id: number, change: Partial<ReportDetail> = {}): ReportDetail {
  return {
    ...listItem(id),
    publisher: "Example Research",
    summary: "全球市場規模達 12.5 億美元，預估年成長 8.2%。",
    key_points: ["重點一", "重點二"],
    key_numbers: [{ type: "市場規模", value: "12.5 億美元", quote: "市場規模達 12.5 億美元" }],
    cited_numbers: [],
    readers: [
      { reader: "PM", score: 3, reason: "產品規劃" },
      { reader: "主管", score: 2, reason: "市場成長" },
    ],
    reader_reason_flag: null,
    relevance_reason: "研究報告，直接相關",
    filter_basis: "full_text",
    summary_basis: "full_text",
    summary_check: "ok",
    summary_check_note: null,
    category_note: null,
    duplicate_reason: null,
    date_status: "ok",
    extract_status: "ok",
    extract_error: null,
    final_url: null,
    status_reason: null,
    summarized_at: "2026-11-20T02:05:00Z",
    summary_prompt_version: "summarize_v4",
    filter_prompt_version: "filter_v4",
    number_evidence: [
      {
        number: "12.5",
        cited_by_ai: true,
        ai_quote: "市場規模達 12.5 億美元",
        source_sentence: "全球市場規模達 12.5 億美元。",
        found: true,
        omitted: false,
        omitted_reason: null,
        places: [{ field: "摘要", text: "全球市場規模達 12.5 億美元，預估年成長 8.2%。" }],
      },
      {
        number: "8.2%",
        cited_by_ai: false,
        ai_quote: null,
        source_sentence: null,
        found: false,
        omitted: false,
        omitted_reason: null,
        places: [{ field: "摘要", text: "全球市場規模達 12.5 億美元，預估年成長 8.2%。" }],
      },
    ],
    english: null,
    english_available: true,
    warnings: [],
    ...change,
  };
}

export function curation(id: number, change: Partial<Curation> = {}): Curation {
  return {
    report_id: id,
    decision: "undecided",
    decided_by: null,
    decided_at: null,
    library: { value: "Public source", auto: "Public source", user: null },
    category: { value: "Competitors", auto: "Competitors", user: null },
    content_type: { value: null, auto: null, user: null },
    report_access: { value: null, auto: null, user: null },
    subcategory_auto: null,
    internal_only: false,
    updated_at: null,
    ...change,
  };
}

export function curationItem(id: number, change: Partial<CurationListItem> = {}): CurationListItem {
  return {
    ...listItem(id),
    readers: [
      { reader: "業務", score: 1, reason: "理由" },
      { reader: "PM", score: 3, reason: "理由" },
    ],
    curation: curation(id),
    warnings: [],
    ...change,
  };
}

export function curationPage(
  items: CurationListItem[],
  total = items.length,
  adoptedTotal = 0,
  pageNo = 1,
): CurationPage {
  return { items, page: pageNo, page_size: 20, total, adopted_total: adoptedTotal };
}
