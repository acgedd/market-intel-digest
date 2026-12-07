# CLAUDE.md

這個檔案給 Claude Code 每次開啟專案時自動讀取。

## 專案一句話

市場情資自動化系統：AI 定時蒐集工業網路與工業電腦的產業報告、寫摘要，client 在儀表板挑選後，系統產生四類讀者的電子報建議。用來參加 Moxa AI 創客獎（投稿截止 2026/12/31）。

## 怎麼跟使用者溝通

- 使用者是台灣的初學者學生，幫 client 做這個專案。
- 用簡短、白話的繁體中文。專有名詞第一次出現時用一句話解釋。
- 程式碼、變數、檔名、commit 訊息用英文。
- 使用者常用語音輸入，可能出現簡體字或同音錯字，直接理解原意，不用提醒。
- 精簡，不寫客套話，不重複總結。
- 大型任務（大量程式、重寫文件、批次操作）先用兩三句說明做法，等使用者確認再動手。
- 正式文件與報告不用表情符號。

## 必讀文件

- 目前計畫：@docs/planning/ROADMAP_市場情資自動化系統_v2.md
- 階段 2 後端 API 計畫（s16，A1–A5 已完成；第 9、10 節是使用者的決定）：`docs/planning/stage2_backend_plan.md`
- s23 設定與排程計畫（使用者 2026-12-03 的 5 個決定；2026-12-04 確認全部小決定、部署到 Agent37、每週排程已開；最後有完成紀錄）：`docs/planning/s23_schedule_plan.md`
- 階段 2 前端計畫（s17，F1–F6 已完成，使用者 2026-11-27 手動驗收通過；「已決定」一節是使用者的決定）：`docs/planning/stage2_frontend_plan.md`
- 開發進度表（每步狀態、負責人、commit）：`docs/planning/ROADMAP.md`
- s21 挑選與歸類後端計畫（第 12 節是使用者的決定）：`docs/planning/s21_backend_plan.md`
- s21 前端計畫（第 9 節是使用者的決定，最後有完成紀錄；2026-12-01 修完剩下的 low 並部署到 Agent37）：`docs/planning/s21_frontend_plan.md`
- s20 上傳頁計畫（使用者 2026-12-05 的 6 個決定、D1–D17、API 合約；2026-12-05 完成並部署到 Agent37，最後有完成紀錄、情境對照表、已知風險）：`docs/planning/s20_upload_plan.md`；驗收例子：`docs/features/s20_upload.feature`；真實 AI 實測證據：`docs/evidence/s20_realtest_20261205.md`
- UI 深色改版（設計文件 `docs/superpowers/specs/2026-12-05-ui-dark-redesign-design.md`；計畫 `docs/superpowers/plans/2026-12-05-ui-dark-redesign.md`；驗收例子 `docs/features/ui_curate.feature` UC-01–14；設計文件第 14 節是完成紀錄）：2026-12-06 使用者驗收通過、合進 main、部署到 Agent37
- 公開網址 CSP 被代理換掉的修正（2026-12-06，驗收例子 C-01–C-08，檔頭有資安審查的提醒）：`docs/features/csp_proxy.feature`；2026-12-06 部署到 Agent37（commit `4e54b17`）
- 動態設計 motion（2026-12-07 完成並部署到 Agent37；使用者把計畫、實作、部署交給 Claude）：設計文件 `docs/superpowers/specs/2026-12-06-motion-design.md`；驗收例子 `docs/features/motion.feature`（M-01–M-16）
- 介面中英切換 i18n（2026-12-06 使用者驗收、部署到 Agent37，commit `65776f3`；L-14 英文字體等使用者選）：計畫 `docs/planning/i18n_plan.md`（介面合約、名詞對照表）；驗收例子 `docs/features/i18n.feature`（L-01–L-15）
- 部署到 Agent37 的每一行指令：`docs/planning/deploy_agent37.md`
- 決策紀錄：@docs/memory/DECISIONS.md
- 目前進度：@docs/memory/STATUS.md
- 詳細需求：`docs/requirements/市場情資自動化系統需求規格書_繁體中文_v2.md`
- 比賽規則與評分：`docs/competition/`（PDF 與 PPTX）

## 硬性規則（任何時候都不能違反）

1. 不讀取、不分析 Confidential 資料夾的檔案。
2. 摘要與電子報不得出現原文沒有的數據；每篇報告都附原文連結。
3. 付費或限制轉載的內容只留連結與摘要，不下載原檔。
4. 系統不寄信、不寫入任何信箱。只產生內容，client 自己寄。
5. 不使用中國的 AI 模型。
6. API key 只放在 `.env`，絕不 commit、絕不印到畫面或紀錄裡。
7. 不修改 `docs/requirements/` 和 `docs/competition/` 裡的檔案（那是客戶與主辦單位的原始文件）。
8. 任何步驟失敗都要記錄並顯示，不能靜默略過。
9. - 下一步工作量大（要改很多檔案、好幾個步驟，或同時有好幾件事）時，先主動告訴使用者：要做哪幾件、大概多久、會不會花錢，等使用者確認再開始。
     - 使用者同意後，Claude 可以自己開多個 agent 分工：Claude 當經理，只分配工作、審查、merge，不自己寫主要程式。
       - worker 各自在自己的 worktree 工作，一件事一個 worker。
       - 每個檢查點開一次唯讀的 reviewer，審過才 merge。
       - 進度寫在 `docs/planning/ROADMAP.md`（狀態、負責人、commit）。
       - 硬性規則和 commit 前檢查一樣適用於每個 worker。
       - 會花錢的實測（Claude、Tavily）和連 Agent37 的動作，worker 不能自己做，要經理先問使用者。
       - 同時開的 worker 預設最多 3 個；worker 一律用 Sonnet（使用者 2026-11-30 要求）。
       - pytest、Vitest、e2e 要一個跑完再跑下一個，同時跑會互相干擾、出現假的失敗。

## 開發方法：AI x BDD（使用者 2026-12-05 決定採用，從 s20 開始）

適用於行為明確的功能（例如 s20 上傳頁、s24 PWA、s28 點數字跳出處）。答案不固定的 AI 輸出品質（摘要、電子報的寫法）不用這套，改用評估集（n4、n5）。小修改也不用。

1. 盤點驗收標準：從需求規格書、路線圖找出這個功能的驗收標準，有衝突的地方先列出來請使用者決定。
2. 寫 Gherkin 例子（「假如／當／那麼」）：放在 `docs/features/<步驟>.feature`，每個情境有編號（例如 U-01）。使用者是 PM，看過例子並確認後才往下做。
3. QA worker 展開測試：把例子補上邊界與攻擊情況，寫成測試。主要流程用 Playwright e2e；資安與細節情況（zip bomb、路徑穿越、副檔名造假等）用 pytest 在 API 層測。測試名稱帶情境編號；另加一個測試，檢查每個情境編號都有對應的測試。寫完時測試應該全部失敗，經理確認後鎖住。
4. RD worker 寫程式（harness + loop）：照測試寫程式，測試沒全過就繼續 debug、修。不准修改 QA 寫的測試檔（reviewer 用 `git diff` 檢查）；最多 5 輪，仍沒全過就停下來交給經理。
5. 全過之後仍要 reviewer（有上傳、登入等就加 security-reviewer）審過才 merge；測試只證明列到的情況。
6. 情境編號對測試的對照表放進該步驟的計畫或 `docs/evidence/`，給階段驗收（s27）與投稿當證據。

不加 pytest-bdd、playwright-bdd 套件：`.feature` 檔是給人看的規格，測試照編號對應。

## UI 設計規範（使用者 2026-12-05 決定；2026-12-06 實作並部署，過程記在 STATUS.md）

整體感覺（使用者原話）：「低調、克制、不廉價，且自帶獨特氣質與品味」。低飽和、極簡、留白。

- 配色（深色，不是純黑）：底 `#1C1C1B`、卡片與目前頁面底色 `#232322`、主要文字 `#EEEDE9`、次要文字 `#B5B4AE`、鼠尾草綠 `#A9B59B`、暖沙 `#C8B48E`、錯誤 `#C2908A`。整站 `color-scheme: dark`。
- 強調色很少用：鼠尾草綠只給「相關度 高」，暖沙只給「相關度 中」。按鈕、目前頁面、數字都不上色。
- 字體：頁面標題、報告標題用思源黑體（Noto Sans TC，標題 600、報告標題 500）；其他用系統黑體。字體檔放進專案（CSP `font-src 'self'`），不連 Google Fonts。不用宋體、不用等寬字當標籤。
- 文字一定要看得清楚：不用調暗的灰字做層級，層級靠字級和字重；次要文字至少約 12px，對比至少 4.5:1。
- 標籤用淡色塊：相關度高 = 鼠尾草綠 14% 透明底＋綠字；相關度中 = 暖沙 14% 透明底＋沙色字；分類 = 很淡的灰底（`rgba(255,255,255,.06)`）。都沒有外框。狀態標籤：只有「需人工確認」用錯誤色，「僅依搜尋摘要」「內部購買」用警告色，其他（含待摘要、可用於電子報）都用淡灰。
- 錯誤與警告提示（使用者 2026-12-05 選）：淡底加亮色字、沒有邊框。錯誤字 `#E3B4AE`、底 `#C2908A` 20%；警告字 `#E2C99A`、底 `#C8A86E` 18%。
- 連結用主要文字色加底線，不用藍色。
- 挑選頁的報告清單用卡片，不用表格。現有表格的四欄（標題、狀態、讀者、決定與分類）內容都要留在卡片裡，不能少功能。排法（使用者 2026-12-05 選）是「上下兩段」：上段標題與日期、來源、摘要、警告、標籤；細線下面一排是讀者（左）與採用和分類（右）。細節見設計文件 7.2 節。
- 卡片：底色 `#232322`、1px 半透明細邊框 `rgba(255,255,255,.07)`、圓角 12、內距 18/20。圓角同心：外層圓角 = 內層圓角 + 內距（外框 14、按鈕 6）。
- 按鈕：中性色（細邊框、文字 `#EEEDE9`）；「已採用」等已完成狀態用淺色實心（`#EEEDE9` 底、深色字）。hover 底色微亮；按下 `scale(.97)`，0.2 秒；`prefers-reduced-motion` 時關掉動畫。`transition` 寫明屬性，不寫 `all`。
- 側欄：目前頁面只用底色 `#232322` 標示，不加左側色條。
- 捲軸：細、半透明深灰（6px，`rgba(255,255,255,.12)`）。
- 數字用 `font-variant-numeric: tabular-nums`。
- 挑選頁標題下的數字列：「待挑選 N　本週新增 N　已採用 N」，數字和文字一樣大、不上色，只加粗變 `#EEEDE9`；點了套用對應篩選（hover 時文字底線）。只有真的會篩選才做成可點。「已採用」不限相關度（電子報從全部已採用的報告挑，2026-12-06 加，UC-14）。
- 不要：純黑底、高飽和色（Apple 藍、螢光橘）、毛玻璃、大陰影、膠囊形按鈕、中文負字距、側欄左側色條、外框標籤、表情符號、低對比灰字。
- 實作：主題色名稱只在 `web/src/index.css` 的 `@theme`（canvas、surface、fg、fg-sub、line、line-strong、chip、sage、sand、danger、danger-base、warn、warn-base、focus），常用 class 組合在 `web/src/lib/ui.ts`（BTN、BTN_STRONG、SEG_ON、INPUT、CARD、ALERT_DANGER、ALERT_WARN、CHIP*、LINK、PAGE_TITLE、FADED、FOCUS_RING）；元件只能用這兩處，不准寫 slate、red、sky 等色號（`ui.test.ts`、`theme.test.ts` 會擋，也檢查對比）。電子報匯出的 HTML（`newsletterMarkdown.ts`）刻意保留淺色色碼。
- 不符合篩選的卡片淡化 85%（`FADED`）；75% 時鼠尾草綠、暖沙標籤對比低於 4.5。
- 字型：`@fontsource/noto-sans-tc` 只載 500、600；只打包 woff2，不內嵌成 `data:`（`web/fontWoff2Only.ts` 的 Vite 外掛與 `assetsInlineLimit`）；字型檔長期快取。
- 窄於 768px 時側欄選單預設收起（手機寬度不出現橫向捲軸）。

## 動態（motion，使用者 2026-12-06 決定；套件 motion.dev 的 `motion`）

- 每個成功的動作同時有原地的勾（`SavedTick`）和右下角通知（`useToasts().success(kind)`，窄於 768px 在頁首下方置中）；同一種成功在通知還在時合併計數（「已採用 3 篇」），3 秒後消失、滑鼠停著暫停。失敗不跳通知。新的成功動作要接上兩者，通知文字放 i18n 的 `toast.*`（單次與 `_n` 兩個 key）。
- 時間只用 `lib/motion.ts` 的 `DUR`（0.15／0.2／0.25 秒）與 `EASE_OUT`；簡單淡入用 CSS `animate-fade-in`（`FADE_IN`）。元件只用 `m.*`（`LazyMotion strict`），不用 `motion.*`。
- 減少動態：`MotionConfig reducedMotion="user"`；進場起點一律經 `useStart()`（去掉位移，避免第一格跳動）。
- CSP：不用 `AnimatePresence mode="popLayout"`、AnimateView（會插 `<style>`；`motion.test.ts` 擋）。
- 通知是不可聚焦的 `div`，不是按鈕（按鈕名「已採用」會撞到每個「採用」按鈕的查詢）；通知只重複畫面上已有的資訊。
- 挑選頁卡片的依序淡入在外層包裝，卡片本身的 `FADED` 不能被行內透明度蓋掉。
- 改 UI 的流程：先做並排樣張給使用者用眼睛挑，Claude 自己多加的改動要標出來；不整套照搬設計 skill 或別人 prompt 的輸出（使用者稱 ui-ux-pro-max 的版本為「ai slop」）。

## 技術選擇

- Python 3.12+（使用者電腦是 Python 3.14、Windows、PowerShell）
- AI：Anthropic Python SDK。`claude-haiku-5-5` 篩選相關度（effort low）；`claude-sonnet-5-5` 摘要、分類、寫電子報（開啟 server-side fallback）。價格寫在 `llm.PRICES`
- 設定檔：TOML（Python 內建 `tomllib`）
- 搜尋：Tavily API，加上 RSS（feedparser）
- 擷取：httpx、trafilatura、pypdf；上傳檔案用 python-pptx、python-docx
- 資料：SQLite、SQLAlchemy；AI 輸出用 Pydantic 驗證
- 後端：FastAPI，即時動態用 Server-Sent Events
- 前端：React、TypeScript、Vite、Tailwind CSS，做成 PWA
- 測試：pytest
- 部署：開發先在 Windows 本機（localhost），完成後搬到 Agent37 沙盒；client 在 Mac 用瀏覽器開啟

## 資料夾結構

```text
CLAUDE.md                 本檔
README.md                 給人看的專案說明（英文，2026-12-06 改寫；不放伺服器位址、client 名稱）
docs/
  requirements/           客戶需求（唯讀，不進 Git）
  competition/            比賽規則、評分尺規、投稿範本（唯讀，不進 Git）
  planning/               路線圖、提示詞
  memory/                 決策紀錄、目前進度（Claude 要維護）
  evidence/               驗收證據（例如填好的人工抽查清單），進 Git
data/                     關鍵字清單、收件人名單（系統讀取；*.xlsx 不進 Git）
  backups/                資料庫快照（不進 Git、不要刪），例如 mir-stage1-accepted-20261125.db（階段 1 驗收版）
  auth.db                 API 登入資料（不進 Git）
config/
  search.toml             可調整的搜尋設定（排除網域、技術類修飾詞、重搜門檻；報告詞在 Excel）
  extract.toml            擷取設定（User-Agent、付費網站清單、同網域間隔、逾時、大小上限）
  filter.toml             篩選設定（送 AI 的長度上限、單次花費上限、prompt 版本）
  summarize.toml          摘要設定（輸入上限、effort、花費上限、SharePoint 子資料夾對照、加入的 14 家競爭者）
  quality.toml            品質檢查設定（近似重複門檻、轉售與轉載網站、內容不足的字數）
  schedule.toml           s23 排程預設（時區、預設關閉、每週一 03:00、每月 AI 上限 US$10、每次搜尋與花費上限、預設主題 P1、擷取重試次數）；設定頁存的值蓋過它
  newsletter.toml         s22 電子報設定（四份 prompt 檔名、每份最多篇數、每 24 小時花費上限、本期重點點數、目標字數（給 AI）與字數上限（檢查用））
  upload.toml             s20 上傳的上限（檔案 75 MB、解壓 300 MB、zip 筆數、授權範圍字數、子程序逾時 60 秒與記憶體上限、抽出文字上限、處理中多久算卡住）
src/mir/
  keywords.py             讀關鍵字清單 Excel（含查詢組合規則）；s23：轉成 keywords.json（write_keyword_json）與讀回；load_pipeline_keywords() 有 MIR_KEYWORDS 就讀 JSON，否則讀 Excel
  db.py                   SQLite：reports、activity_log、s21／s22／s23 的表（app_settings、scheduled_runs 等）；log_activity()
  llm.py                  唯一呼叫 Claude 的地方：call_haiku()、call_sonnet()；每次呼叫前檢查每月 AI 花費上限（超過丟 MonthlyBudgetExceeded）
  prompts/                prompt 檔（*.md）與 load_prompt()
  settings.py             讀 config/*.toml
  search.py               Tavily 搜尋、網址正規化去重、標記排除網域的舊資料
  extract.py              下載網頁與 PDF 轉純文字（robots.txt、付費網站不連線）
  filter.py               日期檢查（程式判斷）；Haiku 相關度篩選（structured outputs + Pydantic 驗證）
  summarize.py            Sonnet 摘要、重點、引用數字、讀者；程式做數字檢查與 SharePoint 分類
  summarize_en.py         英文版摘要（報告頁按 English 才產生，從原文寫；每 24 小時上限在 summarize.toml [english]；重做中文摘要會清掉英文版）
  quality.py              程式品質檢查（python -m mir quality）：數字重查、關鍵數據、競爭者分類、近似重複、內容不足；newsletter_eligible()
  pipeline.py             整條流程（python -m mir run）：關鍵字到摘要再到品質檢查，共用 run_id，印出總結
  review.py               產生 output/review_stage1.md（全部摘要與引用數字抽查）
  curation.py             s21：採用／不採用、人工分類（生效值 = 人工值，否則自動值；internal_only 一律 Internal Insight）、修改歷史；adopted_report_ids() 給 s22 用
  export.py               s21：匯出 zip（安全檔名、每篇 .md、metadata.csv；不含全文）
  newsletter.py           s22：決定每份放哪幾篇（plan_newsletters）、組 Markdown（render_markdown，文字裡的 [ ] * < > 換全形）、Sonnet 產生與數字檢查（generate）、存修改（save_edit）
  topic_names.py          部署用主題名稱檔（只有主題 ID、中文名稱）
  app_settings.py         s23：設定表 app_settings 的讀寫（排程、上限、主題開關）；effective_topics() 決定這次蒐集哪些主題
  budget.py               s23：本月 AI 花費（只算 source 是 claude- 開頭的紀錄）與每月上限；llm.py 每次呼叫前檢查
  scheduler.py            s23：時間點計算、SchedulerLoop 背景執行緒、start_run、reap_stale、spawn_scheduled_run
  scheduled_run.py        s23：python -m mir scheduled-run --row N（排程或立即執行開的子程序；整條流程加重試）
  upload.py               s20：上傳檔案的檢查（大小、格式、Confidential 檔名與屬性、壓縮炸彈、加密、頁數）、抽文字、建報告；process_upload() 做相關度、摘要、品質檢查（只更新這一篇）
  upload_worker.py        s20：讀不可信檔案的部分在子程序跑（run_isolated：逾時、Linux 記憶體上限、清 key、JSON 回傳）
  process_upload.py       s20：python -m mir process-upload --id N（上傳路由開的子程序；紀錄寫 upload_process.log，先遮蔽 key）
  api/                    階段 2 後端 API（FastAPI；寫入只有登入、登出、s21 的兩個 PUT、英文版的 PUT、s22 電子報的兩個 PUT、s23 設定的兩個 PUT（PUT /api/settings、PUT /api/settings/run-now）、s20 的 POST /api/uploads）
    config.py             讀 .env 的 API 設定並驗證（沒設帳號就不啟動）
    database.py           開報告資料庫（MIR_DB_PATH），檢查結構（缺 s21 的表要先 migrate）、拒絕 data/backups/；寫入專用 engine
    passwords.py          內建 scrypt 密碼雜湊
    auth_store.py         data/auth.db：登入狀態、失敗次數、鎖定、登入事件
    security.py           真實 IP（只讀 TRUSTED_PROXIES 帶來的 X-Real-IP，X-Forwarded-For 不讀）、require_session、require_same_origin（CSRF）、只收 JSON
    routes_auth.py        登入、登出、me、要登入的 /docs
    routes_reports.py     報告清單、篩選選項、詳細（每個數字附原文句子，不回傳全文）
    routes_activity.py    動態紀錄清單、執行清單、SSE 即時推送
    routes_curate.py      s21：PUT 決定、PUT 分類、單篇狀態與歷史、挑選清單、匯出 zip
    routes_english.py     PUT /api/reports/{id}/english：第一次呼叫 Sonnet 寫英文版並存起來，之後回傳已存的
    routes_settings.py    s23：GET /api/settings、PUT /api/settings（設定與主題開關）、PUT /api/settings/run-now（立即執行一次）
    routes_newsletter.py  s22：GET /api/newsletter、PUT /api/newsletter/{key}/generate、PUT /api/newsletter/{key}（key = sales、rd、pm、ceo）
    routes_uploads.py     s20：POST /api/uploads（multipart，唯一不是 JSON 的寫入路由）、GET /api/uploads（最近 20 筆）
    routes_web.py         正式模式（MIR_WEB_DIST）才掛：前端頁面與 /assets/（明確路由，不用 StaticFiles）
    app.py                create_app()：所有路由直接掛在 app 上（路由清單測試看得到）
    cli.py                python -m mir api／hash-password／fake-activity／migrate
tests/                    自動測試（用假資料與假 client）
  e2e_seed.py             前端端到端測試用：暫存測試資料庫、小型 keywords.json（三個假主題）、隨機帳號（拒絕正式 mir.db 與 data/）
deploy/                   伺服器用：run.sh、post-restart.sh、.env.server.example（LF 換行；s23 加 MIR_KEYWORDS、MIR_SCHEDULER=false）
scripts/
  make_deploy_bundle.ps1  產生部署包（-DbPath 首次上線，-CodeOnly 更新；-KeywordsPath 產生主題名稱檔）
  verify_deploy_bundle.py 用假資料驗證部署包（解壓、全新 venv、8100 埠實跑、key 掃描）
  set_server_ai_key.py    使用者自己跑：把伺服器專用的 Anthropic key 經 SSH stdin 寫進伺服器 ~/mir/.env（不顯示、不存檔）；--name TAVILY_API_KEY 放搜尋 key
  bundle_tools.py         打包與驗證共用（排除清單、掃描規則；keywords-json 把 Excel 轉成包裡的 data/keywords.json，不含備註、不含停用主題）
web/                      階段 2 前端（React、TypeScript、Vite、Tailwind；node_modules、dist 不進 Git）
  package.json            套件全部鎖確切版本，搭配 package-lock.json；安裝一律 npm ci
  vite.config.ts          開發伺服器 127.0.0.1:5173，/api 轉給 MIR_API_TARGET（預設 127.0.0.1:8000）
  fontWoff2Only.ts        Vite 外掛：思源黑體只打包 woff2、字型不內嵌
  playwright.config.ts    端到端測試：建暫存資料庫 → 後端 8010 → vite preview 5174
  src/lib/                api.ts（唯一呼叫後端的地方）、auth.tsx、reportFilters.ts、activityStream.ts（SSE 重連）、ui.ts（共用 class）、contrast.ts（對比計算）、week.ts（taipeiMonday）、curateCounts.ts（數字列查詢）、timeout.ts（QUIET_REFRESH_TIMEOUT_MS）、motion.ts（動態時間、曲線、useStart）、toasts.tsx（成功通知 ToastProvider、useToasts）等
  src/pages/              LoginPage、ActivityPage、ReportDetailPage、CuratePage（挑選與歸類：報告清單、採用與分類、匯出；舊的 /reports 清單頁已併入，網址會轉到 /curate 並保留篩選）、NewsletterPage（s22 電子報）、SettingsPage（s23 設定：排程、上限、主題、立即執行一次、最近執行）、UploadPage（s20 上傳：表單與最近上傳）、BudgetBanner（超過每月上限的紅字，設定頁與即時動態頁共用）、NotOpenPage
  src/components/         CurationControls（採用與分類，挑選頁和詳細頁共用）、CurateCard（挑選頁卡片：上段內容、下段讀者與決定）、CurateCounts（「待挑選／本週新增」數字列）、CurationPanel、ReportFilterBar、ExportButton、SavedTick（成功時的勾）、PageTitle（各頁標題，從遮罩滑上來）等
  src/lib/notices.tsx     全站的存檔失敗提示（離開頁面後才回來的失敗也看得到）
  src/**/*.test.ts(x)     單元測試（Vitest、假 fetch、假 EventSource）
  e2e/                    Playwright 端到端測試（Chromium、WebKit）；在 worktree 跑要設 `MIR_PYTHON` 指向主目錄的 `.venv\Scripts\python.exe`（worktree 沒有 .venv）
output/                   產生的檢查檔（含報告內容，不進 Git）
mir.db                    SQLite 資料庫（不進 Git）
.venv/                    虛擬環境（Python 3.14，不進 Git）
.env                      API key（不進 Git）
.env.example              key 的範本
```

GitHub：私人儲存庫 `acgedd/market-intel-digest`，分支 `main`。

## 常用指令（PowerShell，在專案根目錄）

```powershell
.\.venv\Scripts\python.exe -m pytest -q                      # 跑全部測試
$env:PYTHONPATH="src"                                        # 執行模組前先設定一次
.\.venv\Scripts\python.exe -m mir.keywords                   # 檢查關鍵字清單
.\.venv\Scripts\python.exe -m mir.llm                        # Haiku 測試呼叫（會花錢，極少）
.\.venv\Scripts\python.exe -m mir.search                     # 3 個 P1 主題搜尋（用 Tavily 額度）
.\.venv\Scripts\python.exe -m mir.search --ids MT-01,TE-01   # 指定主題
.\.venv\Scripts\python.exe -m mir.search --mark-excluded     # 把排除網域的舊資料標為 excluded
.\.venv\Scripts\python.exe -m mir.extract                    # 擷取全文（不花錢，會連到各網站）
.\.venv\Scripts\python.exe -m mir.extract --retry-failed     # 重試失敗的
.\.venv\Scripts\python.exe -m mir.filter                     # 日期檢查（不花錢）
.\.venv\Scripts\python.exe -m mir.filter --relevance --limit 5  # Haiku 篩選（會花錢，每篇約 US$0.001）
.\.venv\Scripts\python.exe -m mir.filter --relevance --ids 4,53 --redo  # 換 prompt 後重新篩選
.\.venv\Scripts\python.exe -m mir.summarize --limit 3       # Sonnet 摘要（會花錢，每篇約 US$0.02-0.05）
.\.venv\Scripts\python.exe -m mir.summarize --ids 4 --redo  # 重新摘要
.\.venv\Scripts\python.exe -m mir run --topics MT-08,CP-02  # 整條流程（會花錢，用 Tavily 額度）
.\.venv\Scripts\python.exe -m mir review               # 產生 output/review_stage1.md（不花錢）
.\.venv\Scripts\python.exe -m mir review --manual      # 產生 output/manual_spotcheck.md（人工抽查 10 篇，固定 seed；列出所有資料型數字）
.\.venv\Scripts\python.exe -m mir review --ev          # 產生 output/ev_inventory.md（展會主題報告盤點，不花錢）
.\.venv\Scripts\python.exe -m mir quality              # 品質檢查（不花錢；換規則後重跑即可更新舊資料）
.\.venv\Scripts\python.exe -m mir.filter --refilter    # 換篩選 prompt 後重跑所有已篩選報告（保留摘要，會花錢）
.\.venv\Scripts\python.exe -m mir.summarize --ids 4 --redo --prompt-version summarize_v3  # 用新 prompt 試跑，不改 config
.\.venv\Scripts\python.exe -m mir run --topics MT-06,MT-07 --summarize-min-relevance 高 --summarize-max-per-topic 3 --summarize-budget 2.5 --max-cost 3 --max-searches 200  # 抽樣摘要，其餘高、中標待摘要
.\.venv\Scripts\python.exe -m mir.filter --refilter --ids 4,108  # 只重新篩選這幾篇（保留摘要），列出相關度變化
.\.venv\Scripts\python.exe -m mir.api hash-password    # 產生 .env 的帳號、密碼雜湊、pepper（密碼不顯示）
$env:MIR_DB_PATH="$env:TEMP\mir-dev.db"                # API 開發用資料庫複本（從 data/backups/ 複製）
.\.venv\Scripts\python.exe -m mir api                  # 後端 API：http://127.0.0.1:8000（/docs 要登入）
.\.venv\Scripts\python.exe -m mir.api fake-activity    # 開發用：每秒寫一筆假動態紀錄到 MIR_DB_PATH（拒絕正式 mir.db）
.\.venv\Scripts\python.exe -m mir.api migrate          # 升級 MIR_DB_PATH（沒設就是 mir.db）加 s21、s22、s23 的表；先自動備份，已是最新就不動
.\.venv\Scripts\python.exe -m mir scheduled-run --row N  # 內部用：排程器或「立即執行一次」開的子程序（整條流程，會花錢）；不要手動跑
$env:MIR_SCHEDULER="true"                              # 本機測排程（只在這個視窗；會花真錢，先用資料庫複本，見 deploy_agent37.md 15.10）；設定頁在網站選單「設定」
.\scripts\make_deploy_bundle.ps1 -DbPath <資料庫> -KeywordsPath <關鍵字 Excel>  # 首次上線部署包（資料庫用 backup API 複製，不改原檔）
.\scripts\make_deploy_bundle.ps1 -CodeOnly -KeywordsPath <關鍵字 Excel>         # 更新用部署包（沒有資料庫）
.\.venv\Scripts\python.exe scripts\verify_deploy_bundle.py --browser  # 用假資料驗證部署包（8100 埠；工作區要先 commit 乾淨）
cd web; npm ci                                         # 前端安裝（照 package-lock.json）
cd web; npm run dev                                    # 前端 http://127.0.0.1:5173（後端要先開在 8000）
cd web; npm test                                       # 前端單元測試（Vitest）
cd web; npm run build                                  # 型別檢查 + 建置 web/dist/
# 用 worktree 的新程式在本機看畫面（從主目錄跑；worktree 沒有 .env，config.ENV_PATH 跟著程式位置找，所以只把 4 個登入欄位讀進來，不載入 AI／搜尋 key）：
#   $env:PYTHONPATH="<worktree>\src"; $env:MIR_DB_PATH="$env:TEMP\mir-ui-review.db"（mir.db 的 sqlite backup 複本，先 python -m mir.api migrate）
#   .\.venv\Scripts\python.exe -c "import os,sys,runpy; from dotenv import dotenv_values; v=dotenv_values('.env'); [os.environ.__setitem__(k,v[k]) for k in ('MIR_ADMIN_USERNAME','MIR_ADMIN_PASSWORD_HASH','MIR_SESSION_PEPPER','COOKIE_SECURE') if v.get(k)]; sys.argv=['mir','api']; runpy.run_module('mir',run_name='__main__',alter_sys=True)"
#   另開視窗：cd <worktree>\web; npm run dev（worktree 第一次先 npm ci）
cd web; npm run e2e                                    # 端到端測試（Chromium、WebKit；暫存資料庫、隨機帳密；第一次先 npx playwright install chromium webkit）
```

使用者本機用桌面的 `C:\Users\acgeddzzz\Desktop\MIR後端工具\`（不進 Git）啟動：`1 啟動後端.bat`、`2 測試即時動態.bat`、`3 啟動前端.bat`、`產生帳號密碼.bat`、`使用步驟.md`。改了啟動方式、指令名稱、`.env` 欄位或網址時，這幾個檔案（含同資料夾的 `.ps1`，要存成 UTF-8 含 BOM）和 `使用步驟.md` 要一起更新。登入用前端登入頁 `http://127.0.0.1:5173/login`。

## 程式慣例

- 呼叫 AI 的程式集中在 `src/mir/llm.py`，其他地方不直接呼叫 SDK，方便之後換模型。
- 每個流程步驟都寫一筆動態紀錄（時間、步驟、關鍵字 ID、來源、結果數量、原因、tokens、錯誤），給儀表板即時顯示。
- prompt 放在獨立檔案（例如 `src/mir/prompts/`），不要寫死在程式中間。Skill.md 會公開主要 prompt。
- 新功能要有對應的 pytest，特別是去重、Confidential 封鎖、分類對應。
- 動態紀錄一律用 `db.log_activity()`；失敗時傳 `error=例外`，status 會自動變 error。紀錄中像 API key 的字串會被遮蔽。
- client 可能想調整的清單或數值（排除網域、修飾詞、門檻）放 `config/*.toml`，由 `settings.py` 讀取並驗證，不要寫死在程式裡。
- 測試用假資料和假 client（`tmp_path` 的 SQLite、程式產生的 Excel、FakeTavily、FakeClient），不連網、不花錢、不依賴 `data/` 的真實檔案。
- 會呼叫付費 API 的實測（Claude、Tavily）先告訴使用者大約花費或額度再跑。
- 命令列程式開頭要 `sys.stdout.reconfigure(encoding="utf-8")`，Windows 主控台預設 cp950 會印不出中文。
- 資料庫新增欄位：在 `db.py` 的 model 加上可為空的欄位即可，`init_db()` 會自動補到舊的資料表。
- commit 前檢查暫存區沒有 `.env`、`data/`、`docs/requirements/`、`docs/competition/`、`output/`、`*.db`，也用 grep 掃 `sk-ant-`、`tvly-` 開頭的字串。
- 數字檢查（`summarize.check_numbers`）只檢查資料型數字：金額、百分比、年份、數量；主題 ID、日期、章節編號、標準名稱不檢查。數字整段比對：4-1、62443-4-1 這類編號是一個整體，「1」不會配到裡面（`summarize.numbers_in`、`identifier_pieces`）。改規則時同步更新 `tests/test_summarize.py`。
- 篩選與摘要的單次花費上限放各自的 config（篩選 US$1、摘要 US$2）；超過就停止並記錄，等使用者決定。
- 抽樣執行後還沒摘要的高、中報告 `summary_pending` 為真（待摘要）；之後補摘要用 `python -m mir.summarize`。
- 電子報只能用 `quality.newsletter_eligible()` 為真的報告（高或中、已摘要、非近似重複、非內容不足），數字只用 `key_numbers` 欄位，讀者優先用 `primary_reader`，其次是 2 分以上的讀者（`summarize.listed_readers`）。
- 電子報（s22）：只用已採用、可用於電子報、摘要不是「需人工確認」的報告；每份最多 8 篇。放哪幾篇由程式決定，AI 只寫本期重點、為什麼要看、精簡摘要；標題、日期、連結、標示由程式填。沒放進去的每篇都列原因（`newsletter.Excluded`）。AI 寫的數字必須在該篇 `key_numbers` 裡，不通過重寫一次（第一次超過 150 秒就不重寫），仍不通過存起來標「需人工確認」。前端 Markdown 只支援 `newsletterMarkdown.ts` 那幾種格式，預覽用 React 元素畫，不用 `dangerouslySetInnerHTML`。
- 讀者理由的禁用句清單在 `config/summarize.toml` 的 `banned_reason_phrases`；命中只重寫理由一次，仍命中記在 `reader_reason_flag`。
- s23 每月 AI 花費上限在 `llm.py` 每次呼叫前檢查（`budget.py`）：台灣時間每月 1 日 00:00 起算，只加總 `activity_log.source` 是 `claude-` 開頭的紀錄（步驟合計列不算，避免重複）；每月上限填 0 = 停止所有 AI 呼叫；超過回 `MonthlyBudgetExceeded`，英文版與電子報回 429。
- s23 排程器只在 API 程序裡、`MIR_SCHEDULER=true` 才啟動（預設 false；e2e 與測試不開）。`scheduled_runs.status`：running、ok、error、interrupted（重開或程序被殺；running 超過 12 小時也當作已死）、skipped（那個時間點因前一次在跑、少 key、超過每月上限沒執行；時間點作廢，之後不補跑）。每次上限（花費、搜尋）停下來算 ok 並附註「達到每次上限，剩下的下次繼續」；達到每月上限算 error。設定剛打開或改時間時只跑之後才到的時間點；睡醒只補最近一個。
- s20 上傳：檢查順序和錯誤代碼照 `s20_upload_plan.md` 的 API 合約，不要調換；Confidential 只由程式看檔名與文件屬性（不看內文、不問 AI），被擋下時紀錄不留檔名、屬性內容、文字。原檔不存，只存抽出的文字；讀 Office 檔與 PDF 屬性一律走 `upload_worker.run_isolated`。上傳的報告不看相關度（D3），標「內部購買，僅限內部使用」、固定 Internal Insight；它的原文連結（詳細頁、電子報、匯出）一律是 SharePoint 連結，沒填就寫「內部購買（無公開連結）」，不用 `upload://` 網址。上傳後的品質檢查用 `run_quality(only_ids=[那篇])`，不改其他報告。新欄位 `reports.processing_started_at`，伺服器要先 `python -m mir.api migrate`。
- 「找到日期」篩選用台灣時間的日子（`routes_reports._taipei_midnight_as_utc`，`created_at` 是 UTC）；日期參數年份不在 1970–9998 回 422。週一 03:00 排程找到的報告算本週。
- 上傳報告的「對照省略」字由後端 `routes_reports.omitted_reason()` 決定：有 SharePoint 連結「對照省略：請看 SharePoint 上的原檔」、沒有「對照省略：內部購買報告，沒有公開原文」；其他報告「對照省略：請看原文連結」。
- 前端算台灣日期用 `Intl.DateTimeFormat(..., {timeZone: "Asia/Taipei"}).formatToParts()`，不靠 `en-CA` 輸出格式（舊 Safari 不同）。
- 挑選頁數字列（`CurateCounts`）：查詢只用預設篩選＋一個條件、`page_size=1` 讀 `total`；點了重設其他篩選；存檔成功或重新載入才重抓；失敗顯示「—」（不顯示 0）並 `console.error`；離開時中止查詢。測試用 `web/src/test/curateFetch.ts` 把數字列查詢和清單查詢分開。
- e2e 的假 AI：`MIR_FAKE_AI=1` 讓 `llm.py` 回固定結果（相關度「低」、不花錢），只在 `ANTHROPIC_API_KEY` 空、`MIR_DB_PATH` 在系統暫存資料夾、沒設 `MIR_WEB_DIST` 時才准啟動；只有上傳路由的 501 檢查視為通過。
- s23「立即執行一次」要同時有：`MIR_SCHEDULER=true`、Tavily key、AI key、本月沒超過上限，否則 501／429；已有一次在跑回 409。排程主題只存和預設（優先級 P1）不同的開關。獨立的命令列（filter、summarize、quality、search、review）仍讀 Excel，只有 pipeline 與排程用 `MIR_KEYWORDS`。
- 換 prompt 版本時新增檔案（例如 filter_v3.md），舊版保留；先用 `--prompt-version` 或少量篇數試跑，使用者確認後才改 config。
- 用 bash heredoc 寫 Python 時不要放反斜線（`\b` 會變成退格字元）；含正規表示式的修改用 Edit 工具。
- API：新路由用 `app.add_api_route` 直接掛在 app 上（新版 FastAPI 的 include_router 會把路由藏起來，路由清單測試看不到）；資料路由一律加 `Depends(require_session)`。不加 StaticFiles、不開 CORS、不回傳 `extracted_text`。
- 寫入路由：依序 `require_session`、`require_same_origin`（標頭 `X-MIR-Request: 1`，Origin／Referer 要等於 Host 或在 `MIR_ALLOWED_ORIGINS`；X-Forwarded-Host 一律不讀）、`require_json`；用寫入專用 engine（`BEGIN IMMEDIATE`，等不到鎖回 503）；修改和歷史在同一交易；每次寫入寫動態紀錄。新增寫入路由要同步改 `tests/test_api.py` 的寫入路由清單測試。
- 登入、登出：先做同一個 Origin 檢查再驗帳密（不用 `X-MIR-Request`）；被 403 擋的不計入 IP 鎖定；沒帶 Origin 照常處理。
- 帶編號的參數（路徑、查詢參數、`Last-Event-ID` 標頭）一律用 `mir.api.ids`（`ReportId`、`BoundedId`、`header_id`）：超過 SQLite 整數上限回 422（標頭則忽略），範圍內找不到回 404。
- `/api/` 網址結尾多斜線一律 404，不轉址。
- CSP：`routes_web.CONTENT_SECURITY_POLICY` 是唯一來源。伺服器啟動時把它（去掉 frame-ancestors）寫成 `<meta>` 插在建置檔 `index.html` 的 `<meta charset>` 後面（`with_csp_meta`），因為公開網址的代理會把 CSP 標頭換成 `frame-ancestors *`；`web/index.html` 原始檔不放 meta（開發模式會被擋）。被別的網站嵌入時 `main.tsx` 只畫 `FramedNotice`，不啟動 App（`lib/framed.ts`）。規格與測試對照：`docs/features/csp_proxy.feature`、`tests/test_csp_coverage.py`。
- 報告詳細頁的原文衍生文字（原文對照句子、`ai_quote`、`cited_numbers`／`key_numbers` 的 quote、檢查備註裡的引用片段）共用一個上限：全文 30% 且最多 2,000 字（只有搜尋片段的報告只套 2,000 字），相同字串算一次；放不下的標 `omitted`，前端顯示灰字「對照省略：請看原文連結」，紅字只給原文真的找不到的數字。截短一律用 `export.py` 的共用函式，數字整段保留或整段丟掉；詳細頁和匯出用同一套。超過 50 字的 number／value 當成壞資料不輸出。
- 自動分類不被人工值覆蓋：人工值只存在 `report_curation`，pipeline 只寫 `reports`。
- 部署包：`tests/`、`docs/`、`CLAUDE.md` 由打包腳本的排除清單排除（不用 .gitattributes export-ignore）。完整 key 樣式必須 0 筆；`sk-ant-`、`tvly-` 開頭字串只准出現在 `db.py` 的兩行遮蔽規則。伺服器更新只換程式，不覆蓋伺服器資料庫。
- API 回傳時間一律 ISO 8601 帶時區（`mir.api.timefmt.iso_utc`，結尾 `Z`）；只有日期的欄位回 `YYYY-MM-DD`。s21 挑選狀態的 `updated_at` 例外，帶毫秒（`iso_utc(..., timespec="milliseconds")`，例如 `2026-12-01T03:04:05.123Z`）。
- API 測試的 SSE 用真的 uvicorn（127.0.0.1 隨機埠），因為 TestClient 會等整個回應結束；串流間隔用設定改短。
- 測試裡不要寫像 key 的字串（`sk-ant-...`、`tvly-...`），要用時在執行時組出來，避免 commit 前檢查與 GitHub 掃描誤判。
- `requirements.txt` 所有套件鎖版本；升級時改版本號、用全新虛擬環境安裝並跑全部測試。
- 前端：npm 套件用 `npm install --save-exact`，commit `package-lock.json`；裝完跑 `npm audit`（高風險 0）。呼叫後端只透過 `web/src/lib/api.ts`（401 自動回登入頁並記住原頁面）。不用 `dangerouslySetInnerHTML`；外部連結先過 `safeExternalUrl`（只允許 http/https）。前端錯誤一定顯示在畫面上並 `console.error`。
- 前端受控的勾選框用 `key` 帶入目前的值（例如 `key={`${level}-${checked}`}`）並加 `autoComplete="off"`：Chromium 曾讓畫面上的勾和網址的篩選條件不一致。
- 即時動態（SSE）連線中每 20 秒打一次公開的 `/api/health`（不用 `/api/auth/me`，避免開著頁面就讓登入不過期）：中間有代理（Vite）時，後端停掉瀏覽器不會收到錯誤，要靠這個檢查才會重連。
- 前端請求要有逾時，逾時當成連線失敗（`ApiError(0)`）顯示在畫面上：挑選頁背景重抓 15 秒（`QUIET_REFRESH_TIMEOUT_MS`）、存檔與確認 30 秒（`SAVE_TIMEOUT_MS`）。用自己的 `timedOut` 旗標判斷逾時，不要只靠 `abort(reason)`：舊版 Safari 一律丟 `AbortError`。
- 挑選頁有存檔還沒結束時，「下一頁」先重抓同一頁（和有淡化的列一樣），避免存檔後清單位移漏掉一篇。
- 用 TaskStop 停掉背景的 `npx vite` 只會停掉外層 shell，node 行程還在，會鎖住 worktree 的 node_modules（刪不掉）。停完要用 PowerShell 找 `node.exe` 命令列含該路徑的行程再停。
- 前端測試不連網：單元測試用 `web/src/test/fakeFetch.ts`、`fakeEventSource.ts`；端到端測試用 `tests/e2e_seed.py` 建的暫存資料庫，帳密在執行時隨機產生、只存在環境變數。

## 每次工作結束前

1. 更新 `docs/memory/STATUS.md`：做完什麼、下一步、卡在哪裡。
2. 有新決定就在 `docs/memory/DECISIONS.md` 加一行（日期、決定、原因）。
3. 使用者要求時才 commit 和 push。GitHub 儲存庫必須是 private。
