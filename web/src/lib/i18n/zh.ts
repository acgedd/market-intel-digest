/**
 * Chinese (Traditional) texts of the interface. The English catalog (en.ts) must have exactly the same keys.
 *
 * Key names: `<area>.<name>`, lower case, words joined by `_`.
 *   app.*, nav.*, layout.*, login.*, common.*, error.*, badge.*, relevance.*, reader.*, lang.*, notice.*, stream.*,
 *   notfound.*, framed.*      round 1 (the shell and the shared parts)
 *   curate.*, detail.*, newsletter.*, upload.*, settings.*, activity.*, step.*   one prefix per page (round 2)
 *   <code from the backend>   an error code is its own key: `auth.bad_credentials`, `budget.monthly_exceeded`, ...
 *                             (`translateCode` looks the code up here; the text is the backend's current Chinese)
 * Texts take `{name}` placeholders; both languages must use the same ones.
 * The names of fixed data values (高 中 低, 業務 研發 PM 主管) are translated for display only, see lib/valueLabels.ts.
 */
export const zh = {
  // ---------- app, menu, header ----------
  "app.title": "市場情資儀表板",
  "nav.activity": "即時動態",
  "nav.upload": "上傳",
  "nav.curate": "挑選與歸類",
  "nav.newsletter": "電子報",
  "nav.settings": "設定",
  "nav.main_menu": "主選單",
  "nav.not_open_badge": "尚未開放",
  "nav.not_open_message": "這個功能尚未開放。",
  "layout.menu_collapse": "收合選單",
  "layout.menu_expand": "展開選單",
  "layout.session_expires": "登入到期：{time}",
  "layout.sign_out": "登出",
  "layout.signing_out": "登出中…",

  // ---------- login ----------
  "login.prompt": "請登入",
  "login.username": "帳號",
  "login.password": "密碼",
  "login.submit": "登入",
  "login.submitting": "登入中…",

  // ---------- language switch ----------
  "lang.zh": "中文",
  "lang.en": "English",
  "settings.language": "語言",

  // ---------- shared ----------
  "common.loading": "載入中…",
  "common.retry": "重試",
  "common.previous": "上一頁",
  "common.next": "下一頁",
  "common.pagination": "分頁",
  "common.close": "關閉",
  "common.unexpected_error": "發生未預期的錯誤，請重新整理",

  // ---------- fixed data values, shown translated (the data itself never changes) ----------
  "relevance.high": "高",
  "relevance.medium": "中",
  "relevance.low": "低",
  "relevance.none": "無關",
  "relevance.unscreened": "未篩選",
  "reader.sales": "業務",
  "reader.rd": "研發",
  "reader.pm": "PM",
  "reader.exec": "主管",

  // ---------- status labels ----------
  "badge.needs_review": "需人工確認",
  "badge.snippet_only": "僅依搜尋摘要",
  "badge.duplicate": "近似重複",
  "badge.insufficient": "內容不足",
  "badge.excluded": "已排除",
  "badge.pending": "待摘要",
  "badge.eligible": "可用於電子報",
  "badge.internal_only": "內部購買，僅限內部使用",
  "badge.ai_low_relevance": "AI 判斷相關度低",

  // ---------- save failure notices (lib/notices.tsx) ----------
  "notice.region": "儲存失敗通知",
  "notice.older": "另有 {n} 則較早的失敗訊息",
  "notice.failed": "報告 #{id} 儲存失敗：{message}",
  "notice.unconfirmed": "報告 #{id} 無法確認是否已儲存：{message}",
  "notice.dismiss": "關閉報告 #{id} 的通知",

  // ---------- messages made by the browser side (lib/api.ts, timeout.ts, auth.tsx, activityStream.ts) ----------
  "error.cannot_reach": "連不到後端",
  "auth.local_backend_hint": "（本機請用桌面的「1 啟動後端.bat」）",
  "error.network": "連不到後端，請確認後端已啟動",
  "error.busy": "系統忙碌，請稍後再試",
  "error.not_found": "找不到資料",
  "error.file_too_large": "檔案太大，上限 75 MB",
  "error.server_unavailable": "伺服器暫時沒有回應（HTTP {status}），請確認後端已啟動",
  "error.bad_response": "伺服器回應格式不對（HTTP {status}）",
  "error.timeout": "伺服器太久沒有回應",
  "auth.expired": "登入已過期，請重新登入",
  "auth.logout_failed": "伺服器可能沒收到登出，請確認",
  "stream.error": "即時動態發生錯誤，已記錄。請重新連線",
  "stream.dropped_auto": "連線中斷，瀏覽器正在自動重新連線…",
  "stream.dropped_checking": "連線中斷，正在確認登入狀態…",
  "stream.retry_in": "第 {attempt} 次重新連線，{seconds} 秒後",
  "stream.hint_too_many": "。如果一直連不上，可能是即時動態連線太多（最多 5 條），請關掉其他分頁",
  "stream.hint_backend_down": "。後端可能沒有啟動",

  // ---------- pages of the shell ----------
  "notfound.title": "找不到這個頁面",
  "notfound.hint": "網址可能打錯了。",
  "notfound.back": "回到即時動態",
  "framed.notice": "這個頁面不能嵌入其他網站。",
  "framed.open": "在新分頁開啟本網址",

  // ---------- backend error codes (the text is what the backend sends today) ----------
  "auth.bad_credentials": "帳號或密碼錯誤",
  "auth.not_logged_in": "請先登入",
  "auth.login_locked": "登入失敗太多次，請 {minutes} 分鐘後再試",
  "request.bad_origin": "請求來源不符，已拒絕",
  "request.missing_csrf": "缺少安全標頭，請從儀表板操作",
  "request.json_only": "只接受 Content-Type: application/json",
  "request.invalid": "參數錯誤",
  "report.not_found": "找不到這篇報告",
  "budget.monthly_exceeded": "本月 AI 花費 US${spent_usd} 已達上限 US${limit_usd}，停止呼叫 AI",
  "settings.run_already_running": "已經有一次蒐集在執行",

  // ---------- round 2, page curate / detail / newsletter (worker B): add below this line ----------


  // ---------- round 2, page upload / settings / activity / steps (worker C): add below this line ----------
} as const;
