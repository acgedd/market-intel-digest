# 目前進度

最後更新：2026-11-11

## 現在在哪個階段

階段 1（第一步）進行中。關鍵字、資料庫、Claude 呼叫、搜尋已完成；下一步是擷取全文。

## Git

- GitHub 私人儲存庫 `acgedd/market-intel-digest`，分支 `main`。
- 已推上去的最新 commit：`71c0171`（llm.py）。
- 尚未 commit：search.py、settings.py、`config/search.toml`、keywords.py 與 db.py 的修改、對應測試、memory 文件、CLAUDE.md。
- 內部文件（`docs/requirements/`、`docs/competition/`、`data/*.xlsx`）不進 Git，只在本機。部署到 Agent37 時要另外複製 `data/`。

## 已完成的模組（全部 112 個測試通過）

| 模組 | 做什麼 | 測試 |
|---|---|---|
| `keywords.py` | 讀關鍵字清單、產品線錨點、排除與消歧、查詢組合規則；只取啟用 = Y | 23 |
| `db.py` | reports、activity_log 兩張表；`log_activity()`；遮蔽 key；自動補新欄位 | 22 |
| `llm.py` | `call_haiku()`（effort low）、`call_sonnet()`（server-side fallback）；每次呼叫記 tokens 與估計費用 | 12 |
| `prompts/` | `load_prompt()` 讀 `*.md`，變數用 `$name` | （含在 llm 測試） |
| `settings.py` | 讀 `config/search.toml`（排除網域、技術類修飾詞與報告詞、重搜門檻） | 15 |
| `search.py` | Tavily 搜尋、查詢組合規則、12 個月（展會 24 個月）、排除社群網域、網址正規化去重、技術類不足 3 篇自動重搜 | 40 |

關鍵字清單實際內容：59 個主題（P1 40、P2 15、P3 4）、產品線 9、排除與消歧 20、查詢組合規則 6。

## 實測紀錄

- Haiku 測試呼叫成功（20/4 tokens，US$0.000004），Anthropic key 可用。
- 搜尋 MT-01、EV-01、TE-01（run_id `e9a8202d8e8f428495d5a38d096cb981`）：9 次查詢，找到 90 筆，新增 81 筆。這次還沒排除社群網站。
- 改規則後重搜 TE-01（run_id `6a91c60d890a4807b49a8881fcab1f41`）：3 次查詢，新增 20 筆，未觸發重搜；結果從產品販售頁變成市場報告頁。
- `mir.db` 目前約 101 筆報告（status=new），都還沒擷取全文。

## 下一步（階段 1）

1. `extract.py`：用 httpx + trafilatura 抓網頁全文、pypdf 抓 PDF。
   - 從網頁補抓發布日期，再檢查一次 12 個月（Tavily general 模式不回傳日期，目前 101 筆全無日期）。
   - 付費或限制轉載的頁面（例如 giiresearch、factmr、dataintelo 等報告介紹頁）只留連結與摘要，不下載原檔。
   - 失敗要寫 activity_log，不能略過。
2. `filter.py`：Haiku 判斷相關度；產品販售頁標低相關；套用排除與消歧規則。
3. `summarize.py`：Sonnet 摘要與分類；檢查摘要中的數字都在原文出現。
4. 串成一條流程，跑一次確認能產出 10 篇以上有摘要的報告（階段 1 完成標準）。

## 待使用者決定

- 第一次搜尋留下的 12 筆社群網站要不要刪掉（排除規則只對新搜尋生效）。
- 報告詞用使用者指定的 5 個，與關鍵字清單「報告型態」列不完全相同（見 DECISIONS.md）。

## 待 client 確認

- Q1 整理人實際每月花幾小時（效益分數依據）。
- Q2 資料來源是否同意（路線圖第 6 節）；目前已排除 8 個社群網站。
- Q3 展會類報告歸到哪個子資料夾。
- Q4「建議補充競爭者」14 家是否納入。

## 已知風險

- 規則第 12 條：機密資訊與未授權第三方內容不得輸入未經公司核准的外部 AI。使用者表示 Claude 可用；內部購買報告上傳前仍要小心。
- 投稿資格：作品須由投稿者本人或團隊完成，由 client 自行處理。
- Tavily 免費額度：目前約用掉 12 次。全部 59 個主題跑一次約 180 次以上，要注意每月上限。
