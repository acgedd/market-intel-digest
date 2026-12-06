# 介面中英切換（i18n）計畫

2026-12-06 起草；同日使用者確認 D1–D6 全照建議、名詞對照表（改兩處，見第 4 節），說「直接開始做」。驗收例子：`docs/features/i18n.feature`（L-01–L-15）。

## 1. 為什麼

client 要整個網頁變成英文。使用者 2026-12-06 決定：

- 只改介面（UI），AI 寫的內容不改。
- 在設定頁可以中英切換（比賽在台灣，展示時可用中文）。
- 後端回傳、顯示在畫面上的訊息也要改。
- 英文字體由使用者自己選。

需求規格書與路線圖沒有提到語言，沒有衝突。

## 2. 使用者的決定（2026-12-06 全部照建議）

| 編號 | 問題 | 建議 |
| --- | --- | --- |
| D1 | 第一次打開（瀏覽器沒選過）用哪個語言 | English（client 是主要使用者；展示前在設定頁切成中文一次即可） |
| D2 | 語言選擇記在哪 | 瀏覽器（localStorage），每台電腦各自記；不存伺服器，所以登入頁也能照選擇顯示，切換不用寫入路由 |
| D3 | 只在設定頁能切，還是登入頁也放一個小切換 | 只在設定頁（照使用者說的）；登入頁跟著瀏覽器記住的選擇 |
| D4 | 英文字體 | 使用者選。條件：開放授權（OFL 等）、有 woff2、放進專案（`font-src 'self'`）。選定前英文模式先用系統字體 |
| D5 | 電子報匯出的 Markdown（「本期重點」等標籤）要不要跟著換 | 不換：那是要寄給讀者的內容，不是介面 |
| D6 | 資料裡的固定值（相關度 高／中／低、讀者 業務／研發／PM／主管） | 只在顯示時翻譯；資料庫和網址參數不變 |

## 3. 做法

### 3.1 前端

- 新增 `web/src/lib/i18n/`：`zh.ts`（中文，從現有字串搬過來）、`en.ts`（英文，型別要求和 `zh.ts` 同一組代碼，少一個就編譯失敗）、`index.tsx`（`LanguageProvider`、`useT()`、`t(key, params)`、localStorage 讀寫、設定 `<html lang>`）。
- 頁面與元件的中文字全部換成 `t("...")`。`steps.ts`、`badges.ts`、`nav.ts`、讀者與相關度的顯示也走對照檔。
- 設定頁加「語言／Language」：`中文`、`English` 兩個選項（用現有 `SEG_ON` 樣式），點了立刻生效。
- `FramedNotice`（被嵌入時）在 App 啟動前顯示，直接讀 localStorage 決定語言（L-15）。
- 測試環境預設中文：現有中文比對的測試不用改；新測試明確切到英文。
- 防漏測試（像 `ui.test.ts` 擋色號那樣）：頁面與元件檔（不含測試、不含 `i18n/`）不准有中文字（L-12）。

### 3.2 後端

原則：後端給「代碼＋參數」，中英文字都由前端對照檔產生；後端仍附原本的中文字，前端找不到代碼就顯示它（L-06 最後一條）。

- 錯誤回應：`{"detail": "中文", "code": "auth.bad_credentials", "params": {...}}`。`detail` 不變，舊前端照常可用。
- 即時動態：`activity_log` 加兩個可為空欄位 `reason_code`、`reason_params`（JSON）；`log_activity(reason=..., reason_code=..., reason_params=...)`；API 與 SSE 一起回傳。舊紀錄沒有代碼，顯示原本的 `reason`（L-07）。伺服器要先 `python -m mir.api migrate`（加欄位）。
- 報告詳細頁的「對照省略」（`omitted_reason()`）、電子報「沒放進去的原因」（`newsletter.Excluded`）、品質檢查備註的固定說明：同樣加代碼。
- 防漏測試：API 路由模組回傳的 `detail` 都有 `code`（L-12）。
- 不改：命令列與伺服器啟動訊息（只有管理者看）、prompt、AI 輸出、電子報 Markdown。

### 3.3 版面

- 英文較長：每頁在 375px 與 1280px 各截圖比對中英兩版（L-10）；按鈕不換行時改成可換行或縮短英文。
- 英文字體選定後（D4）加進 `@theme`，只在 `:lang(en)` 套用；中文字照舊走思源黑體。

### 3.4 介面合約（QA 與 RD 共用，不准各自改）

- 前端 `web/src/lib/i18n/`：`zh.ts`、`en.ts`（`en` 的型別 = `Record<keyof typeof zh, string>`）、`index.tsx`（`LanguageProvider`、`useT()` 回傳 `t(key, params?)`、`useLang()` 回傳 `[lang, setLang]`）。參數寫法 `{name}`。
- localStorage 鍵 `mir.lang`，值 `"zh-Hant"` 或 `"en"`；沒有或不合法 = `"en"`（D1）。`document.documentElement.lang` 跟著換。
- Vitest setup 與 e2e 預設 `zh-Hant`（現有中文比對測試不改）；英文情境明確切換。
- 設定頁語言切換：`role="radiogroup"`，名稱中文「語言」、英文「Language」；兩個 `role="radio"` 選項，名稱固定「中文」「English」（兩種語言都一樣）；點了立刻生效，不呼叫後端。
- 後端錯誤回應：`{"detail": "<原中文>", "code": "<點分代碼>", "params": {...}}`；`detail` 照舊。`params` 只放顯示要用的數字、日期、上限等，不放路徑、SQL、key、檔名。
- `activity_log` 加可為空欄位 `reason_code`（文字）、`reason_params`（JSON 文字）；`db.log_activity(..., reason_code=None, reason_params=None)`；`/api/activity` 清單與 SSE 每筆都帶 `reason_code`、`reason_params`（物件或 null）。伺服器要 `python -m mir.api migrate`。
- 報告詳細：數字對照省略的地方另帶 `omitted_code`（`omitted.see_source`、`omitted.see_sharepoint`、`omitted.internal_no_public`）。
- 電子報 `Excluded`：另帶 `code`、`params`。品質檢查備註：固定說明另帶代碼。
- 前端找不到代碼時，一律顯示後端原本的 `detail`／`reason`／文字，不顯示代碼本身、不顯示空白。

#### 3.4.1 經理補充（2026-12-06，QA 寫測試時補的空白，經理確認）

- 代碼名稱以 `web/src/test/i18nContract.ts` 與 `tests/i18n_codes.py` 為準（兩份由測試保持一致）；上傳路由原有的單字代碼（`busy` 等）照舊。代碼格式 `^[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*)*$`。
- 品質檢查備註：`summary_check_note_code`（文字）、`summary_check_note_params`（物件或 null）。
- `newsletter.Excluded` 加欄位 `code`、`params`；`GET /api/newsletter` 的每筆 excluded 都帶。
- `reason_params` 存 JSON 文字、回傳物件或 null；存壞的值回 null，不讓清單壞掉。
- 錯誤回應 `{detail, code, params?}`，`params` 是平的物件。`src/mir/api/*.py`（`routes_web.py` 除外）不留沒有 `code` 的 `HTTPException`。
- 後端送出的固定中文標籤也要能翻：電子報讀者分頁標題（例如「研發（R&D）」）改由前端用讀者值翻；報告詳細頁數字對照的 `places[].field`（「摘要」「重點 1」「研發理由」）另帶 `field_code`／`field_params`（`field.summary`、`field.key_point` {n}、`field.reader_reason` {reader}）。
- 名詞補充：無關 = Not relevant；未篩選 = Not screened。
- 資料固定值（「高」「業務」等）只能寫在 `lib/reportFilters.ts`、`lib/curateFilters.ts`（掃描不含）；頁面與元件不准寫中文。
- 舊測試：約 29 個 `r.json() == {"detail": ...}` 完全相等的斷言（`test_api.py`、`test_curate_api.py`、`test_newsletter_api.py`、`test_settings_api.py`、`test_upload_api.py`），以及 `Sidebar.test.tsx`、`steps.test.ts`、`badges.test.ts`、`api.test.ts`、`LoginPage.test.tsx` 從產品模組匯入中文常數的地方：RD 可以**只**為了新格式改這些舊測試（補 `code`／改匯入），不改測的行為；QA 這次新加的測試檔一律不准改。`framed.spec.ts` 若因 iframe 的 localStorage 分區（讀不到 `mir.lang`，依 D1 顯示英文）而失敗，可只改它預期的文字。
- Playwright 全域 `storageState` 預設 `mir.lang = zh-Hant`（經理加在 `playwright.config.ts`）；`i18n.spec.ts` 自己蓋掉。

## 4. 名詞對照表（使用者 2026-12-06 確認，worker 一律照這張）

| 中文 | English | 備註 |
| --- | --- | --- |
| 市場情資儀表板 | Market Intelligence Dashboard | 網站名稱 |
| 即時動態 | Live Activity | 側欄 |
| 上傳 | Upload | 側欄 |
| 挑選與歸類 | Review & Classify | 側欄 |
| 電子報 | Newsletter | 側欄 |
| 設定 | Settings | 側欄 |
| 尚未開放 | Coming soon | |
| 登入／登出 | Sign in／Sign out | |
| 帳號／密碼 | Username／Password | |
| 帳號或密碼錯誤 | Incorrect username or password | |
| 報告 | Report | |
| 標題 | Title | |
| 發布日期 | Published | |
| 發布單位 | Publisher | |
| 找到日期 | Found on | |
| 來源網域 | Source domain | |
| 原文連結 | Source link | |
| 主題 | Topic | |
| 摘要 | Summary | |
| 重點 | Key points | |
| 引用數字 | Cited figures | |
| 關鍵數據 | Key figures | |
| 相關度 | Relevance | |
| 高／中／低 | High／Medium／Low | |
| 讀者 | Readers | |
| 主要讀者 | Primary reader | |
| 業務／研發／PM／主管 | Sales／R&D／PM／Executive | 報告詳細頁英文版的 `READER_EN`（原 Product management、Executives）一併改 |
| 採用／不採用／未決定 | Adopt／Reject／Undecided | 按鈕 |
| 已採用 | Adopted | 狀態、數字列 |
| 待挑選 | Need to review | 數字列（使用者 2026-12-06 指定 need to 開頭） |
| 本週新增 | New this week | 數字列 |
| 分類 | Category | |
| 文件庫 | Library | Public source／Internal Insight 原本就是英文 |
| 子資料夾 | Subfolder | |
| 自動／人工 | Auto／Manual | 分類來源 |
| 修改紀錄 | Change history | |
| 需人工確認 | Needs manual check | 狀態標籤（避免和 Need to review 太像） |
| 僅依搜尋摘要 | Search snippet only | |
| 近似重複 | Near-duplicate | |
| 內容不足 | Insufficient content | |
| 已排除 | Excluded | |
| 待摘要 | Summary pending | |
| 可用於電子報 | Newsletter-ready | |
| 內部購買，僅限內部使用 | Purchased report, internal use only | |
| 授權範圍 | License scope | 上傳 |
| 對照省略：請看原文連結 | Comparison omitted: see the source link | |
| 篩選／清除篩選 | Filter／Clear filters | |
| 全部／全選／全不選 | All／Select all／Select none | |
| 上一頁／下一頁 | Previous／Next | |
| 匯出 | Export | |
| 產生／重新產生 | Generate／Regenerate | 電子報 |
| 本期重點 | Highlights | 只用在介面；電子報內容不改（D5） |
| 複製 | Copy | |
| 排程 | Schedule | |
| 立即執行一次 | Run now | |
| 最近執行 | Recent runs | |
| 執行中／成功／失敗／已中斷／已略過 | Running／Succeeded／Failed／Interrupted／Skipped | |
| 本月 AI 花費 | AI spend this month | |
| 每月上限 | Monthly limit | |
| 已達上限 | Limit reached | |
| 已連線／連線中…／重新連線中… | Connected／Connecting…／Reconnecting… | |
| 載入中…／儲存中…／已儲存 | Loading…／Saving…／Saved | |
| 儲存失敗 | Couldn't save | |
| 連不到後端 | Can't reach the server | |
| 發生未預期的錯誤 | Something went wrong | |
| 重試 | Retry | |
| 語言 | Language | 設定頁 |

## 5. 分工（照 CLAUDE.md 規則 9，使用者確認例子後才開始）

經理 Claude 只分配、審查、merge。worker 用 Sonnet，同時最多 3 個，各自一個 worktree。

1. 經理：先做好 `i18n/` 骨架（Provider、`useT`、空的對照檔型別）與後端 `code` 的回應格式，讓三個 RD 不互相等。
2. QA worker：照 L-01–L-15 寫測試（Vitest、Playwright e2e、pytest），測試名稱帶編號，另加編號覆蓋測試；寫完應全部失敗，經理確認後鎖住。
3. RD worker（三個同時）：
   - A：`i18n/` 機制、設定頁語言切換、登入頁、側欄、Layout、FramedNotice、通用元件（StateViews、Pager、notices、Badges）。
   - B：挑選與歸類（CuratePage、CurateCard、CurateCounts、CurationControls、ReportFilterBar、ExportButton）、報告詳細頁、電子報頁。
   - C：上傳頁、設定頁其他文字、即時動態頁與 `steps.ts`；後端代碼（錯誤、`activity_log` 兩個欄位與 migrate、`omitted_reason`、`Excluded`、品質備註）。
   - 對照檔衝突：每人只加自己頁面的代碼，代碼用頁面名當前綴（`curate.*`、`upload.*`），經理 merge 時合併。
4. 每個 RD 檢查點開唯讀 reviewer；後端有改回應格式與資料庫，加 security-reviewer 看有沒有把內部資訊帶到 `params`。
5. 全部合併後依序跑 pytest、Vitest、build、e2e（一個跑完再跑下一個）、`verify_deploy_bundle.py --browser`。
6. 使用者目視驗收中英兩版（每頁並排截圖）→ push → 部署 Agent37（先問；要 migrate）。

時間：約 1.5–2 天。花費：不呼叫 Claude API、Tavily；Claude Code 用量較大。

## 6. 已知風險

- 英文翻譯是 Claude 寫的；專有詞以第 4 節為準，其他句子使用者驗收時看。
- 即時動態的舊紀錄、AI 內容、主題名稱仍是中文，英文模式會中英混雜（已在範圍說明）。
- 測試大量用中文比對：測試環境預設中文可避開大部分修改，但 e2e 新增英文情境會變長。
