/** Chinese names for activity_log steps. Steps not listed are shown with their own name. */
export const STEP_NAMES: Record<string, string> = {
  search: "搜尋",
  search_query: "搜尋",
  search_run: "搜尋（整批）",
  search_fallback: "重新搜尋",
  exclude_existing: "排除舊資料",
  extract: "擷取全文",
  extract_run: "擷取（整批）",
  date_check: "日期檢查",
  date_check_run: "日期檢查（整批）",
  filter: "相關度篩選",
  filter_run: "篩選（整批）",
  filter_result: "篩選結果",
  filter_reset: "篩選重設",
  summarize: "摘要",
  summarize_run: "摘要（整批）",
  summarize_result: "摘要結果",
  summarize_reset: "摘要重設",
  quality: "品質檢查",
  quality_run: "品質檢查（整批）",
  pipeline_step: "流程步驟",
  pipeline_run: "整體執行",
  review_file: "產生檢查檔",
  manual_spotcheck_file: "產生人工抽查清單",
  ev_inventory_file: "產生展會盤點",
  llm_ping: "AI 測試呼叫",
  auth: "登入事件",
  api_error: "API 錯誤",
  dev_fake: "測試用假紀錄",
};

export function stepName(step: string): string {
  return STEP_NAMES[step] ?? step;
}
