# 目前進度

最後更新：2026-11-12

## 現在在哪個階段

階段 1（第一步）進行中。關鍵字、資料庫、Claude 呼叫、搜尋、擷取全文、日期檢查、Haiku 相關度篩選已完成。篩選只實測 5 篇，**等使用者確認結果後才跑其餘報告**。

## Git

- GitHub 私人儲存庫 `acgedd/market-intel-digest`，分支 `main`。
- 已推上去的最新 commit：`8f69003`（擷取、日期檢查、報告詞改從 Excel 讀取）。本次的 Haiku 篩選**尚未 commit**。
- 內部文件（`docs/requirements/`、`docs/competition/`、`data/*.xlsx`）不進 Git，只在本機。部署到 Agent37 時要另外複製 `data/`。

## 已完成的模組（全部 199 個測試通過）

| 模組 | 做什麼 | 測試 |
|---|---|---|
| `keywords.py` | 讀關鍵字清單、產品線錨點、排除與消歧、查詢組合規則（含「報告型態」報告詞）；只取啟用 = Y | 27 |
| `db.py` | reports、activity_log；`log_activity()`；`list_reports()` 預設不含 excluded；遮蔽 key；自動補新欄位 | 22 |
| `llm.py` | `call_haiku()`（effort low）、`call_sonnet()`（server-side fallback）；可選 `json_schema`（structured outputs）；每次呼叫記 tokens 與估計費用 | 12 |
| `prompts/` | `load_prompt()` 讀 `*.md`，變數用 `$name`；`filter_v1.md`、`filter_v1_input.md` | （含在 llm、filter 測試） |
| `settings.py` | 讀 `config/search.toml`、`config/extract.toml`、`config/filter.toml` | 28 |
| `search.py` | Tavily 搜尋；技術類英文查詢加英文報告詞、中文查詢加中文報告詞，不足 3 篇重搜；排除社群網域；`--mark-excluded` 標記舊資料 | 45 |
| `extract.py` | httpx 下載；trafilatura 取網頁正文、網站名稱、日期；pypdf 讀 PDF（只在記憶體）；付費網站不連線；robots.txt；同網域間隔 1 秒；內部位址不連線（SSRF 防護）；全文不截斷 | 39 |
| `filter.py` | 日期檢查（程式判斷）；Haiku 相關度篩選：全文前 8,000 字或只有摘要、Excel 規則填入 prompt、structured outputs + Pydantic 驗證、無關的改 filtered_out、單次花費上限 US$1 | 26 |

## 實測紀錄

- Haiku 測試呼叫成功，Anthropic key 可用。
- 搜尋 MT-01、EV-01、TE-01 共新增 101 筆（兩次 run，見 activity_log）。
- 標記社群網站：13 筆標為 excluded（原因「社群網站，依設定排除」）。
- 擷取（run_id `578495691f2849649f12574ac94929db`）處理 88 篇：成功 45、付費只留連結 20、被禁止 13、失敗 10。不花錢。
- 日期檢查（run_id `2447cb217e3e4af3819c134c5d40ca1d`）：在期限內 45、日期不明 40、超過 12 個月排除 3。
- Haiku 篩選 5 篇（run_id `b6761c95621c45d39a290cd4cb555d74`），共 US$0.0057，每篇約 9,500 到 13,000 輸入 tokens、100 到 155 輸出 tokens：
  - #4 iot-analytics（全文）：中
  - #53 Arc 瀏覽器文章（全文）：無關，ARC 消歧規則有生效
  - #58 robofiber 產品頁（全文，日期不明）：低，產品頁
  - #85 dataintelo（付費，只有摘要）：高，研究報告
  - #97 reuters Tesla（被擋，只有摘要）：無關
- 目前還有 75 篇 status=new 等待篩選。全部跑完估計約 US$0.08。

## 下一步（階段 1）

1. 使用者確認 5 篇結果後，跑其餘 75 篇：`python -m mir.filter --relevance`。
2. `summarize.py`：Sonnet 摘要與分類；設輸入長度上限；檢查摘要中的數字都在原文出現。只有摘要的報告，摘要只能根據 snippet 寫、畫面標示，數字只跟 snippet 比對。
3. 串成一條流程（搜尋、擷取、日期檢查、篩選、摘要），跑一次確認能產出 10 篇以上有摘要的報告（階段 1 完成標準）。

## 可考慮的改進（未做）

- prompt caching：system prompt 約 9,000 tokens，每篇都重送。開啟快取後輸入費用約可降到原本的兩成。目前全部篩選只約 US$0.08，暫不急。
- 理由長度：prompt 要求 60 字以內，實測有到 70 字左右（驗證上限 120 字，沒有出錯）。

## 階段 2 再做（已決定）

- `--retry-failed` 放進排程：只重試逾時、5xx、連線錯誤；同一篇最多 3 次，超過標「永久失敗」。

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
- SSRF 防護尚未防 DNS rebinding（檢查與連線之間 IP 被換掉）。部署到 Agent37 前評估是否要把連線固定到檢查過的 IP（自動安全審查 2026-11-12 再次提出）。
- PDF 解析沒有頁數與解壓上限：惡意 PDF（壓縮炸彈）可能吃光記憶體。下載大小有 30 MB 上限（以解壓後的位元組計算），但 pypdf 解析內部壓縮串流沒有限制。部署前評估加頁數上限或在子程序中解析（自動安全審查 2026-11-12 提出）。
