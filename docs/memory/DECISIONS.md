# 決策紀錄

新的決定加在最下面。格式：日期｜決定｜原因或來源。

| 日期 | 決定 | 原因或來源 |
|---|---|---|
| 2026-11-10 | 文件用繁體中文，程式碼用英文 | 使用者要求 |
| 2026-11-10 | 系統放在伺服器上，不跑在 client 的筆電 | 筆電會睡眠；需要定時執行 |
| 2026-11-10 | 可以使用外部雲端服務 | client 確認比賽允許 |
| 2026-11-10 | 不使用中國的 AI 模型 | client |
| 2026-11-10 | AI 模型用 Claude（Haiku 篩選、Sonnet 摘要） | 使用者選擇；確認公司允許使用 Claude |
| 2026-11-10 | 搜尋用 Tavily，加上 RSS | 能直接回傳網頁全文，免費額度夠用 |
| 2026-11-10 | 做網頁應用程式加 PWA，不做 Mac 原生 app | Windows 無法打包簽章 Mac app；需要伺服器常駐與多人共用 |
| 2026-11-10 | 程式碼推到 GitHub 私人儲存庫，從第一天開始 | 版本紀錄；資料含客戶公司名稱 |
| 2026-11-11 | 比賽是 Moxa AI 創客獎，截止 2026/12/31，可多次投稿 | 參賽規則 v1.1 |
| 2026-11-11 | client 負責投稿與背書主管 | client |
| 2026-11-11 | 主機用 Agent37 沙盒；開發先在 Windows 本機 | 使用者 |
| 2026-11-11 | SharePoint 由 client 手動上傳，系統只分類與打包下載 | client |
| 2026-11-11 | 系統完全不處理信箱，只產生電子報內容 | client |
| 2026-11-11 | 移除主管核准流程 | client 自己把關 |
| 2026-11-11 | 電子報分四類讀者：業務（生意機會）、研發（技術趨勢）、產品經理（競爭者與產品機會）、高階主管（市場趨勢與重大決策訊息） | client |
| 2026-11-11 | 每份電子報：開頭寫給誰與本期重點；推薦報告附「為什麼要看」 | client |
| 2026-11-11 | 摘要與電子報都用 Sonnet 5.5 | 使用者 |
| 2026-11-11 | 階段 2 完成就先投稿一次，依 AI 評審評語再改 | 規則允許多次投稿，以最後一次為準 |
| 2026-11-11 | `docs/requirements/`、`docs/competition/`、`data/*.xlsx` 不進 Git，只留本機；部署時另外複製 | 使用者要求內部文件盡量不上傳；收件人名單可能含個資 |
| 2026-11-11 | 虛擬環境用 Python 3.14（`.venv`） | 使用者電腦預設版本，套件皆可安裝 |
| 2026-11-11 | Sonnet 5.5 呼叫開啟 server-side fallback（`fallbacks="default"`） | 被安全機制誤擋時自動換模型重跑，避免流程中斷；實際回答的模型記在 activity_log |
| 2026-11-11 | Haiku 篩選預設 effort = low | 篩選是簡單判斷，壓低費用與延遲 |
| 2026-11-11 | 費用是依官方價目表的估計值，價格寫在 `llm.PRICES` | 調價時只改一處；實際帳單以 Anthropic Console 為準 |
| 2026-11-11 | 搜尋排除社群網站：facebook.com、x.com、twitter.com、instagram.com、tiktok.com、reddit.com、youtube.com、linkedin.com（含子網域）。清單放 `config/search.toml`，client 可自行增減。**資料來源範圍仍待 client 確認（Q2）** | 使用者決定；社群貼文多為轉述、價值低且難擷取 |
| 2026-11-11 | 技術類查詢一律加工業修飾詞（英文 industrial、OT、factory，設定在 `config/search.toml`；中文用查詢組合規則「技術」列的工業、工廠），再加報告詞（見下一筆） | 使用者決定，依查詢組合規則「技術」與「報告型態」；實測後結果從產品販售頁轉為市場報告頁 |
| 2026-11-11 | 技術類主題（英文與中文查詢都是）加報告詞後可用結果少於 3 篇，自動用不加報告詞的查詢重搜，寫入 activity_log（step=search_fallback）。可用結果包含資料庫已有的網址 | 使用者決定；計入已有網址，避免第二次執行時誤觸重搜 |
| 2026-11-11 | 報告詞改從關鍵字清單「查詢組合規則 > 報告型態」列讀取，不寫死在程式或設定檔；英文查詢用英文詞（market research report、white paper、industry survey、analyst report、trend report、forecast），中文查詢用中文詞（標竿報告）。原本使用者指定的 5 個詞已移除 | 使用者決定（取代同日「使用指定 5 個詞」的決定）；client 改 Excel 即可生效 |
| 2026-11-11 | 產品販售頁不在搜尋階段刪除，交給 Haiku 篩選標為低相關 | 使用者決定 |
| 2026-11-11 | 查詢中的多字修飾詞加引號（例 "market report"），所有類別適用 | 讓 Tavily 找完整詞組，不拆字 |
| 2026-11-11 | 被規則排除的報告不刪除，改 status=excluded 並在 status_reason 寫原因；儀表板預設不顯示（`db.list_reports()`），動態紀錄保留。第一次搜尋留下的 13 筆社群網站已標為「社群網站，依設定排除」 | 使用者決定；保留紀錄可追溯 |
| 2026-11-11 | 付費或限制轉載網站清單放 `config/extract.toml`（gii、dataintelo、marketsandmarkets、factmr 等 16 個），這些網站完全不連線，只留連結與搜尋摘要（extract_status=restricted） | 硬性規則 3；清單由 client 自行修改 |
| 2026-11-11 | 擷取有禮貌：User-Agent 寫明 MIR-Digest 與用途；遵守 robots.txt（4xx 視為無規則，5xx 視為全部禁止，依 RFC 9309）；同網域請求間隔至少 1 秒；轉址逐站檢查 | 使用者要求 |
| 2026-11-11 | 擷取結果分四種：ok；restricted（付費網站或 HTTP 401/402）；blocked（robots.txt 禁止或 HTTP 403）；failed（其他，原因記在 extract_error） | 使用者要求 403 與 401/402 分開 |
| 2026-11-11 | 全文存入資料庫不截斷；送給 AI 時才限制長度（篩選與摘要時處理） | 使用者決定；Haiku 5.5 輸入超過 10 萬 tokens 價格變 5 倍 |
| 2026-11-11 | 日期檢查放在 `filter.py`、呼叫 Haiku 之前，用程式判斷：超過 12 個月標 excluded（原因「發布超過 12 個月」）；展會（EV 開頭或 Industry Event）保留 24 個月（當屆與前一屆）；抓不到日期標 date_status=unknown（日期不明）並保留 | 使用者決定；不花 AI 費用 |
| 2026-11-11 | 發布日期來源順序：Tavily → 網頁中繼資料（trafilatura）→ htmldate 深度搜尋；PDF 用建立日期。發布單位用網站名稱，抓不到填網域 | 不自行推測；動態紀錄記下日期來源 |
| 2026-11-11 | 擷取加 SSRF 防護：每次連線前（含轉址與 robots.txt）只允許 http/https，且網域解析出的 IP 必須是公開位址，否則標 blocked（internal address）。尚未防 DNS rebinding（檢查與連線之間 IP 被換掉），部署到 Agent37 前再評估 | 自動安全審查提出；網址來自搜尋結果與轉址，系統跑在伺服器上，不能被導向內網或雲端中繼資料服務 |
| 2026-11-12 | Haiku 篩選輸入：標題、發布者、日期（或「日期不明」）、搜尋主題 ID，加全文前 8,000 字；付費、被擋、失敗的報告只送搜尋摘要，標 filter_basis=snippet_only（只有摘要）。長度上限、輸出上限、單次花費上限（US$1）、prompt 版本放 `config/filter.toml` | 使用者決定；全文仍完整存在資料庫 |
| 2026-11-12 | 篩選 prompt 檔名帶版本（`prompts/filter_v1.md` 與 `filter_v1_input.md`）；消歧、排除、產品線、主題、報告型態規則在執行時從關鍵字清單 Excel 填入；附 3 個正例與 3 個反例 | 使用者要求；client 改 Excel 即生效；比賽評 Prompt 設計 |
| 2026-11-12 | 篩選輸出用 structured outputs（JSON schema，主題 ID 與產品線限定 Excel 裡的值），再用 Pydantic 驗證：相關度（高/中/低/無關）、一句理由、主題 ID、產品線、報告型態（研究報告/新聞稿/產品頁）。驗證失敗記錯誤，報告保持未篩選，下次重跑 | 使用者要求；失敗不能靜默略過 |
| 2026-11-12 | 判「無關」的報告改 status=filtered_out（原因「AI 判定無關：理由」），不刪除；高、中、低留在 new 等摘要 | 與 excluded 相同做法，可追溯 |
| 2026-11-12 | 單次篩選累計花費達 `max_cost_usd_per_run`（US$1）就停止並記錄，等人決定 | 使用者要求超過 US$1 停下來問 |
| 2026-11-12 | 之後的 summarize：只有摘要的報告，摘要只能根據 snippet 寫，畫面要標示；數字檢查只跟 snippet 比對 | 使用者決定（尚未實作） |
| 2026-11-12 | `--retry-failed` 放進排程，但只重試逾時、5xx、連線錯誤；403、robots、restricted 不重試；同一篇最多 3 次，超過標「永久失敗」並記錄原因。排程在階段 2，屆時一起改 extract.py | 使用者決定（尚未實作） |
| 2026-11-12 | 篩選 prompt 改 filter_v2：「研究機構或分析師的報告（市場研究、趨勢、預測、白皮書），且內容直接對應至少一個主題 ID」一律為「高」，不需要提到產品線；理由改為 80 字以內，不做硬性驗證。v1 保留供追溯，85 篇全部用 v2 重新篩選 | 使用者決定；通用規則，不為單篇調整 |
| 2026-11-12 | 篩選輸出上限 600 改 1500 tokens | Haiku 5.5 預設開 thinking，思考 token 也算輸出，600 會截斷 |
| 2026-11-12 | Prompt caching：固定內容（規則、範例、Excel 表格）放 system 並設 cache_control，每篇報告放 user message；activity_log 新增 cache_read_tokens、cache_write_tokens，reason 記估計節省金額 | 使用者要求；篩選 85 篇省約 US$0.07 |
| 2026-11-12 | PDF 安全上限放 `config/extract.toml`：頁數 300、解析逾時 60 秒、每個串流與整份文件解壓後各 50 MB；PDF 在子程序解析，超過就標 failed 並寫原因。下載大小上限沿用 30 MB。DNS rebinding 維持部署前處理 | 使用者決定；自動安全審查提出壓縮炸彈與總量問題 |
| 2026-11-12 | 報告內容填入 prompt 前，把 `<report_content>`、`<source_text>` 標籤改成方括號，避免內容跳出資料區塊（prompt injection 防護） | 自動安全審查提出 |
| 2026-11-12 | summarize：對象為相關度高與中；claude-sonnet-5-5、effort medium；輸入上限 30,000 字；輸出摘要（150-250 字，不硬性驗證）、3-5 重點、引用數字（附原文句）、讀者（業務/研發/PM/主管，各附理由）；設定放 `config/summarize.toml` | 使用者決定 |
| 2026-11-12 | 數字檢查用程式：摘要、重點、讀者理由中的每個數字都必須出現在 AI 看到的原文（標題加內容；只有摘要的報告就是 snippet）；引用句必須逐字出現在原文且含該數字。不過就重寫一次，還不過標 summary_check=needs_review（需人工確認）並記下問題 | 使用者決定；硬性規則 2 |
| 2026-11-12 | 只有摘要的報告，摘要開頭由程式加「【僅依搜尋摘要】」 | 使用者決定；由程式加比交給 AI 可靠 |
| 2026-11-12 | SharePoint 分類由程式依主題類別對照：搜尋來的一律 Public source；Market Trend→Market Trend、Key Competitor→Competitors、Technology→Technology、Industry Event→Market Trend（註記「待確認 Q3」）。主題以搜尋主題為主（篩選也確認時），否則用篩選的第一個主題。對照表放 `config/summarize.toml`，Q3 確定後 client 自己改 | 使用者決定 |
| 2026-11-13 | 數字檢查只查「資料型」數字：金額（有貨幣符號或億、萬、million、billion 等單位）、百分比（含 CAGR）、預測年份（19xx、20xx）、數量（數字後面接單位或量詞，或 1,000 以上）。主題 ID（MT-01）、日期（2026-11-12、11 月 20 日、Nov 20, 2025）、章節編號（第 3 章、Section 4）、標準與產品名稱（IEC 62443、Wi-Fi 7、Q3）、補零編號（01）不檢查。引用句仍要逐字出現在原文 | 使用者決定；#4 第一次因「01」「20」誤判而重寫 |
| 2026-11-13 | 摘要單次花費上限從 US$1 改為 US$2（`config/summarize.toml`），篩選維持 US$1 | 使用者決定；一次摘要 30 篇預估超過 US$1 |
| 2026-11-13 | 新增整條流程指令 `python -m mir run --topics ...`：讀關鍵字、搜尋、擷取、日期檢查、篩選、摘要共用一個 run_id；每步寫 pipeline_step，最後寫 pipeline_run 並印出各步數量、失敗數、花費。擷取、篩選、摘要只處理本次搜尋新增的報告（`--all-pending` 才補做舊的）；某一步出錯就記錄並略過後面的步驟 | 使用者要求；限定本次報告可控制花費 |
| 2026-11-13 | 檢查檔 `python -m mir review` 產生 `output/review_stage1.md`（`output/` 加入 .gitignore，因為含報告內容）；最後附抽查：隨機抽有全文的摘要，用程式把每個引用數字對回全文中的字元位置，seed 寫在檔案裡可重現 | 使用者要求；階段 1 人工抽查標準 |
| 2026-11-13 | 篩選結果「低」可以沒有主題 ID（高、中仍必須有）。原本會變成錯誤，報告每次執行都重送、一直花錢 | #81、#105 兩次都是 Haiku 判「低」但沒給主題；「低」不會進摘要，不需要主題 |
