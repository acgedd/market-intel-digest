# 目前進度

最後更新：2026-11-13

## 現在在哪個階段

階段 1（第一步）程式全部完成，自動檢查都通過；**只差使用者人工抽查 10 篇摘要**（用 `output/review_stage1.md`）。通過後進階段 2。

## 階段 1 完成標準對照（路線圖第 9 節）

| 標準 | 狀態 | 證據 |
|---|---|---|
| 執行一次產出 10 篇以上有摘要的報告 | 完成 | `python -m mir run --topics MT-08,CP-02`（run_id `525799d3adb345169d8a3749c0e8a027`）一次跑完：新報告 54 篇，摘要 24 篇 |
| 每篇都有原文連結 | 完成 | 57 篇已摘要的報告都有 url；review 檔每篇列出來源連結 |
| 人工抽查 10 篇，摘要中的數字都能在原文找到 | 部分完成 | 程式抽查 3 篇（seed 2026）：21 個引用數字全部對回原文位置。程式數字檢查：57 篇中 56 篇通過，1 篇（#110）標「需人工確認」。**人工抽查 10 篇待使用者做** |
| 動態紀錄能完整重現這次執行的每一步 | 完成 | 同一個 run_id 下有 search_query、extract、date_check、filter、filter_result、summarize、summarize_result 每篇一筆，各步驟 *_run 總結、6 筆 pipeline_step、1 筆 pipeline_run |

## Git

- GitHub 私人儲存庫 `acgedd/market-intel-digest`，分支 `main`。
- 已推上去的最新 commit：`fe82d0e`（整條流程指令、review 檔與抽查）。
- `fe82d0e` 的自動安全審查因 API 忙碌（HTTP 429）沒有完成，之後也不會自動重跑；已人工檢查新程式（review 檔輸出、流程錯誤處理、數字檢查的正規表示式），沒有發現問題。
- 內部文件（`docs/requirements/`、`docs/competition/`、`data/*.xlsx`）與 `output/` 不進 Git。部署到 Agent37 時要另外複製 `data/`。

## 已完成的模組（全部 273 個測試通過）

| 模組 | 做什麼 |
|---|---|
| `keywords.py` | 讀關鍵字清單、產品線錨點、排除與消歧、查詢組合規則；只取啟用 = Y |
| `db.py` | reports、activity_log（含快取 token 欄位）；`log_activity()`；遮蔽 key；自動補新欄位 |
| `llm.py` | `call_haiku()`、`call_sonnet()`；structured outputs、prompt caching；記 tokens、快取、費用、估計節省 |
| `prompts/` | `load_prompt()`；`neutralize_tags()`（prompt injection 防護）；filter_v1、filter_v2、summarize_v1 |
| `settings.py` | 讀 `config/` 的 search、extract、filter、summarize 四個設定檔並驗證 |
| `search.py` | Tavily 搜尋、報告詞、重搜、排除社群網域 |
| `extract.py` | 下載網頁與 PDF；robots.txt、付費網站不連線、SSRF 防護；PDF 子程序解析與上限 |
| `filter.py` | 日期檢查；Haiku 相關度篩選（v2 prompt、caching、單次上限 US$1、`--redo`） |
| `summarize.py` | Sonnet 摘要；程式數字檢查（只查金額、百分比、年份、數量）；只有摘要加標示；SharePoint 分類；單次上限 US$2 |
| `pipeline.py` | `python -m mir run`：關鍵字到摘要一條龍，共用 run_id，印出各步數量、失敗數、花費 |
| `review.py` | `python -m mir review`：產生 `output/review_stage1.md`，最後附引用數字抽查 |

## 實測紀錄

- 第一批（MT-01、TE-01、EV-01）：搜尋 101 筆，85 篇進篩選；高 11、中 22、低 24、無關 28。高、中 33 篇全部摘要：30 篇 US$0.458（重寫 6 次，全部通過）＋先前 3 篇 US$0.105。
- 整條流程（MT-08 CRA、CP-02 Belden）：查詢 6 次、新增 54 篇；擷取全文 36、付費 1、禁止 2、失敗 15；日期排除 1；篩選 高 11、中 13、低 6、無關 22、錯誤 1；摘要 24 篇（通過 23、需人工確認 1）。花費 US$0.529。
  - 篩選錯誤 #105：Haiku 判「低」但沒給主題 ID（之前 #81 也一樣）。改成「低」可以沒有主題 ID 後重跑成功。
  - 擷取失敗 15 篇：逾時 5、HTTP 404 4、連線中斷 2、HTTP 429 1、DNS 1、內容太短 1、PDF 3,570 頁超過上限 1。都記在 activity_log，改用搜尋摘要篩選。
- 這次 session 的 API 花費約 US$0.99（摘要 0.458 + 整條流程 0.529 + 重跑篩選 0.0004）。
- 已摘要 57 篇：全文 39、只有摘要 18；需人工確認 1（#110，數字「5」在原文找不到）。

## 下一步

1. 使用者用 `output/review_stage1.md` 人工抽查 10 篇，確認數字與內容品質（特別看 #110）。使用者已看過 review 檔的整理方式，表示可以；10 篇數字抽查尚未回報。
2. 與 client 確認 Q2（資料來源，附上方付費與被擋網站清單）、Q3（展會子資料夾）。
3. 抽查通過後進階段 2（儀表板、四份電子報、上傳、匯出、登入、PWA、部署、排程）。

## 可考慮的改進（未做）

- 引用數字有時引用 prompt 標頭的「發布日期：2025-12-02」，不是原文句子，觸發重寫（#70、#71、#80）。下一版 prompt（summarize_v2）可註明日期不必引用。
- summarize 的 system prompt 約 2,100 tokens，快取效果有限；主要花費在 thinking 與輸出。可試 effort low。
- 擷取逾時 20 秒有 5 篇失敗，可考慮調高，或在排程中重試（階段 2 已決定的 `--retry-failed` 規則）。

## 階段 2 再做（已決定）

- `--retry-failed` 放進排程：只重試逾時、5xx、連線錯誤；同一篇最多 3 次，超過標「永久失敗」。
- 儀表板上「只有摘要」與「需人工確認」要明顯標示。

## 待 client 確認

- Q1 整理人實際每月花幾小時（效益分數依據）。
- Q2 資料來源是否同意（路線圖第 6 節）；目前已排除 8 個社群網站。見下方風險「高相關報告很多只有摘要」。
- Q3 展會類報告歸到哪個子資料夾（目前先放 Market Trend，註記「待確認 Q3」，改 `config/summarize.toml` 即可）。
- Q4「建議補充競爭者」14 家是否納入。
- 付費網站清單（`config/extract.toml`）由 client 自行增減。

## 已知風險

- **高相關報告很多只有摘要**：第一批篩選時「高」11 篇裡有 8 篇只有搜尋摘要（付費或被擋）；加上整條流程後，「高」22 篇中 10 篇只有摘要。這些摘要只根據一小段搜尋摘要，內容有限。討論 Q2 資料來源時使用。
  - 「高」只有摘要的 10 篇：dataintelo.com 3（付費）、marketsandmarkets.com 1（付費）、giiresearch.com 1（付費）、factmr.com 1（付費）、sciencedirect.com 1（禁止）、takepoint.co 1（禁止）、dataguard.com 1（失敗）、enisa.europa.eu 1（失敗）。
  - 全部報告中最常被擋或付費的網站（篇數；括號內為高或中相關篇數）：cn.gii.tw 付費 10（0）、dataintelo.com 付費 4（4）、marketsandmarkets.com 付費 2（2）、mordorintelligence.com 付費 2（0）、come-star.com 禁止 2（0）、tavily.com 失敗 2（0）；以下各 1 篇：takepoint.co 禁止（1）、sciencedirect.com 禁止（1）、grandviewresearch.com 付費（1）、giiresearch.com 付費（1）、factmr.com 付費（1）、globenewswire.com 禁止（1）、ieeexplore.ieee.org 失敗（1）、indexbox.io 失敗（1）、we-conect.com 失敗（1）、bhp.com.tw 失敗（1）。
- 規則第 12 條：機密資訊與未授權第三方內容不得輸入未經公司核准的外部 AI。使用者表示 Claude 可用；內部購買報告上傳前仍要小心。
- 投稿資格：作品須由投稿者本人或團隊完成，由 client 自行處理。
- Tavily 免費額度：目前約用掉 18 次。全部 59 個主題跑一次約 180 次以上，要注意每月上限。
- 付費與被禁止的報告大多沒有發布日期，只能靠搜尋摘要；會是「日期不明」。
- SSRF 防護尚未防 DNS rebinding（檢查與連線之間 IP 被換掉）。部署到 Agent37 前處理。
- PDF 子程序沒有作業系統層級的記憶體上限（Windows 需要 Job Object）；目前靠解壓上限與逾時保護。
