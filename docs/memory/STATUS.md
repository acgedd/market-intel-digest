# 目前進度

最後更新：2026-11-11

## 現在在哪個階段

階段 1（第一步）進行中。關鍵字、資料庫、Claude 呼叫、搜尋、擷取全文、日期檢查已完成；下一步是 Haiku 相關度篩選。

## Git

- GitHub 私人儲存庫 `acgedd/market-intel-digest`，分支 `main`。
- 已推上去的最新 commit：`5edac74`。本次的擷取、日期檢查、報告詞改從 Excel 讀取**尚未 commit**。
- 內部文件（`docs/requirements/`、`docs/competition/`、`data/*.xlsx`）不進 Git，只在本機。部署到 Agent37 時要另外複製 `data/`。

## 已完成的模組（全部 171 個測試通過）

| 模組 | 做什麼 | 測試 |
|---|---|---|
| `keywords.py` | 讀關鍵字清單、產品線錨點、排除與消歧、查詢組合規則（含「報告型態」報告詞）；只取啟用 = Y | 27 |
| `db.py` | reports、activity_log；`log_activity()`；`list_reports()` 預設不含 excluded；遮蔽 key；自動補新欄位 | 22 |
| `llm.py` | `call_haiku()`（effort low）、`call_sonnet()`（server-side fallback）；每次呼叫記 tokens 與估計費用 | 12 |
| `prompts/` | `load_prompt()` 讀 `*.md`，變數用 `$name` | （含在 llm 測試） |
| `settings.py` | 讀 `config/search.toml`、`config/extract.toml` | 19 |
| `search.py` | Tavily 搜尋；技術類英文查詢加英文報告詞、中文查詢加中文報告詞，不足 3 篇重搜；排除社群網域；`--mark-excluded` 標記舊資料 | 45 |
| `extract.py` | httpx 下載；trafilatura 取網頁正文、網站名稱、日期；pypdf 讀 PDF（只在記憶體）；付費網站不連線；robots.txt；同網域間隔 1 秒；內部位址不連線（SSRF 防護）；全文不截斷 | 39 |
| `filter.py` | 目前只有日期檢查（程式判斷、不花 AI 費用）：超過 12 個月排除、展會 24 個月、日期不明保留 | 7 |

## 實測紀錄

- Haiku 測試呼叫成功，Anthropic key 可用。
- 搜尋 MT-01、EV-01、TE-01 共新增 101 筆（兩次 run，見 activity_log）。
- 標記社群網站：13 筆標為 excluded（原因「社群網站，依設定排除」）。之前說 12 筆是漏數 reddit 1 筆。
- 擷取（run_id `578495691f2849649f12574ac94929db`）處理 88 篇：成功 45、付費只留連結 20、被禁止 13（HTTP 403 10 筆、robots.txt 3 筆）、失敗 10（需要 JavaScript 或內容太少 6、HTTP 404 3、DNS 失敗 1）。不花錢。
- 日期檢查（run_id `2447cb217e3e4af3819c134c5d40ca1d`）：在期限內 45、日期不明 40、超過 12 個月排除 3（gridconnect、emerson、digitaljournal）。日期不明的 40 筆：付費 20、被禁止 13、失敗 6、擷取成功 1。
- 目前 status=new 共 85 筆：有全文 42 筆（41 筆日期 ok、1 筆日期不明）、付費只有搜尋摘要 20 筆、被禁止 13 筆、失敗 10 筆。

## 下一步（階段 1）

1. `filter.py` 第二部分：Haiku 判斷相關度；產品販售頁標低相關；套用排除與消歧規則。
   - **送給 AI 的文字要有長度上限**：Haiku 5.5 輸入超過 10 萬 tokens 價格變 5 倍。全文在資料庫不截斷，送出前才截取，篩選用的上限可以比摘要小很多。
   - 付費（restricted）報告只用搜尋摘要（snippet）判斷。
   - 日期不明的報告照樣篩選，在結果中標出來。
2. `summarize.py`：Sonnet 摘要與分類；一樣要設輸入長度上限；檢查摘要中的數字都在原文出現。
3. 串成一條流程（搜尋 → 擷取 → 日期檢查 → 篩選 → 摘要），跑一次確認能產出 10 篇以上有摘要的報告（階段 1 完成標準）。

## 待使用者決定

- 被禁止（13）與失敗（10）的報告怎麼處理：目前只留連結與搜尋摘要；篩選時可以跟付費報告一樣用摘要判斷。
- `--retry-failed` 要不要放進定時排程（只對暫時性網路錯誤有用）。

## 待 client 確認

- Q1 整理人實際每月花幾小時（效益分數依據）。
- Q2 資料來源是否同意（路線圖第 6 節）；目前已排除 8 個社群網站。
- Q3 展會類報告歸到哪個子資料夾。
- Q4「建議補充競爭者」14 家是否納入。
- 付費網站清單（`config/extract.toml`）由 client 自行增減。

## 已知風險

- 規則第 12 條：機密資訊與未授權第三方內容不得輸入未經公司核准的外部 AI。使用者表示 Claude 可用；內部購買報告上傳前仍要小心。
- 投稿資格：作品須由投稿者本人或團隊完成，由 client 自行處理。
- Tavily 免費額度：目前約用掉 12 次。全部 59 個主題跑一次約 180 次以上，要注意每月上限。
- 付費與被禁止的報告都沒有發布日期，只能靠搜尋摘要；它們會一直是「日期不明」。
- SSRF 防護尚未防 DNS rebinding（檢查與連線之間 IP 被換掉）。部署到 Agent37 前評估是否要把連線固定到檢查過的 IP。
