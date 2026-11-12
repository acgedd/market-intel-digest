# 目前進度

最後更新：2026-11-12

## 現在在哪個階段

階段 1（第一步）進行中。搜尋、擷取、日期檢查、Haiku 篩選（85 篇全部完成）已完成；Sonnet 摘要已完成程式與測試，只實測 3 篇，**等使用者確認結果後才跑其餘報告**。

## Git

- GitHub 私人儲存庫 `acgedd/market-intel-digest`，分支 `main`。
- 已推上去的最新 commit：`f382cf8`（Haiku 篩選、prompt caching、PDF 安全上限）。
- **尚未 commit**：summarize.py 與測試、summarize prompt 與設定、PDF 解碼總量上限、prompt injection 標籤處理、文件更新。
- 內部文件（`docs/requirements/`、`docs/competition/`、`data/*.xlsx`）不進 Git，只在本機。部署到 Agent37 時要另外複製 `data/`。

## 已完成的模組（全部 248 個測試通過）

| 模組 | 做什麼 |
|---|---|
| `keywords.py` | 讀關鍵字清單、產品線錨點、排除與消歧、查詢組合規則；只取啟用 = Y |
| `db.py` | reports、activity_log（含快取 token 欄位）；`log_activity()`；遮蔽 key；自動補新欄位 |
| `llm.py` | `call_haiku()`、`call_sonnet()`；可選 `json_schema`（structured outputs）與 `cache_system`（prompt caching）；記 tokens、快取 tokens、費用、估計節省 |
| `prompts/` | `load_prompt()`；`neutralize_tags()`（prompt injection 防護）；filter_v1、filter_v2、summarize_v1（含 input、retry） |
| `settings.py` | 讀 `config/` 的 search、extract、filter、summarize 四個設定檔並驗證 |
| `search.py` | Tavily 搜尋、報告詞、重搜、排除社群網域 |
| `extract.py` | 下載網頁與 PDF；robots.txt、付費網站不連線、SSRF 防護；PDF 在子程序解析，有頁數、時間、解壓大小上限 |
| `filter.py` | 日期檢查；Haiku 相關度篩選（v2 prompt、caching、單次花費上限、`--redo`） |
| `summarize.py` | Sonnet 摘要、重點、引用數字、讀者；程式數字檢查（不過重寫一次，再不過需人工確認）；只有摘要加標示；SharePoint 分類對照；`--redo` |

## 實測紀錄

- 搜尋 101 筆；社群網站 13 筆 excluded；擷取 88 篇；日期檢查排除 3 篇。
- **篩選（filter_v2，85 篇全部完成）**：高 11、中 22、低 24、無關 28。只有摘要的 41 篇（高 8、中 8、低 9、無關 18）。
  - 篩選總花費 US$0.0316（含 v1 試跑 US$0.0057），共 92 次呼叫；快取讀 798,338 tokens，估計省 US$0.072。
  - 第一次全跑有 2 篇錯誤：#11 輸出被截斷（thinking 吃掉 600 上限），#81 判「低」卻沒給主題 ID。上限改 1500 後重跑，兩篇都成功（都是「低」）。
- **摘要實測 3 篇**（run_id `7b56b03aed47403f8bc1e09991515871`），共 US$0.1049，快取省 US$0.011：
  - #4 iot-analytics（全文）：第一次有「01」「20」兩個數字在原文找不到，重寫一次後通過。Market Trend，US$0.0516。
  - #18 marketdataforecast（全文，截到 30,000 字）：通過，11 個引用數字。Market Trend，US$0.0342。
  - #85 dataintelo（只有摘要）：通過，開頭有【僅依搜尋摘要】。Technology，US$0.0191。

## 下一步（階段 1）

1. 使用者確認 3 篇摘要後，跑其餘 30 篇高、中報告：`python -m mir.summarize`。估計約 US$1.0 到 1.2，**會碰到單次 US$1 上限而停下**，需要分兩次跑或調高上限。
2. 串成一條流程（搜尋、擷取、日期檢查、篩選、摘要），跑一次確認能產出 10 篇以上有摘要的報告（階段 1 完成標準）。
3. 人工抽查 10 篇摘要的數字（階段 1 完成標準）。

## 可考慮的改進（未做）

- summarize 的 system prompt 約 2,100 tokens，快取效果有限；主要花費在 thinking 與輸出。可以試 effort low 比較品質與花費。
- 摘要字數：#4 254 字略超過 250（不硬性驗證）。

## 階段 2 再做（已決定）

- `--retry-failed` 放進排程：只重試逾時、5xx、連線錯誤；同一篇最多 3 次，超過標「永久失敗」。
- 儀表板上「只有摘要」與「需人工確認」要明顯標示。

## 待 client 確認

- Q1 整理人實際每月花幾小時（效益分數依據）。
- Q2 資料來源是否同意（路線圖第 6 節）；目前已排除 8 個社群網站。
- Q3 展會類報告歸到哪個子資料夾（目前先放 Market Trend，註記「待確認 Q3」，改 `config/summarize.toml` 即可）。
- Q4「建議補充競爭者」14 家是否納入。
- 付費網站清單（`config/extract.toml`）由 client 自行增減。

## 已知風險

- 規則第 12 條：機密資訊與未授權第三方內容不得輸入未經公司核准的外部 AI。使用者表示 Claude 可用；內部購買報告上傳前仍要小心。
- 投稿資格：作品須由投稿者本人或團隊完成，由 client 自行處理。
- Tavily 免費額度：目前約用掉 12 次。全部 59 個主題跑一次約 180 次以上，要注意每月上限。
- 付費與被禁止的報告都沒有發布日期，只能靠搜尋摘要；它們會一直是「日期不明」。
- 只有摘要的報告也可能被判「高」（例如付費市場報告），內容只根據搜尋摘要；儀表板要讓 client 看得出來。
- SSRF 防護尚未防 DNS rebinding（檢查與連線之間 IP 被換掉）。部署到 Agent37 前處理。
- PDF 子程序沒有作業系統層級的記憶體上限（Windows 需要 Job Object）；目前靠解壓上限與逾時保護。
