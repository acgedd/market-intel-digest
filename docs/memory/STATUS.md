# 目前進度

最後更新：2026-11-15

## 現在在哪個階段

階段 1 完成。40 個 P1 主題都跑過搜尋與篩選；「高」已全部摘要（排除近似重複 9 篇、內容不足 7 篇），「中」112 篇待摘要。摘要 prompt 改 summarize_v4（要求 230 字以內）。需人工確認剩 1 篇（#795，261 字）。下一步：使用者填 `output/manual_spotcheck.md`（10 篇人工抽查），然後進階段 2。

## 階段 1 完成標準對照（路線圖第 9 節）

| 標準 | 狀態 | 證據 |
|---|---|---|
| 執行一次產出 10 篇以上有摘要的報告 | 完成 | 35 個 P1 主題一次執行（run_id `e7dc6b90451a49ccb877e2d4590624a3`）產出 58 篇摘要；之前 `--topics MT-08,CP-02` 產出 24 篇 |
| 每篇都有原文連結 | 完成 | 138 篇已摘要的報告都有 url |
| 人工抽查 10 篇，摘要中的數字都能在原文找到 | 程式完成，人工待填 | `python -m mir review --sample 10 --seed 2115`：74 個引用數字全部對回原文。人工抽查清單 `output/manual_spotcheck.md`（seed 20261115，10 篇、61 個數字；每篇列出摘要、重點、讀者理由全文，每個數字標明所在欄位與句子，原文句子同篇只貼一次）等使用者勾選 |
| 動態紀錄能完整重現這次執行的每一步 | 完成 | 同一個 run_id 下 3,730 筆紀錄、16 種步驟（search_query、extract、date_check、filter、quality、summarize、pipeline_step、pipeline_run 等） |

## 品質修正（2026-11-13，使用者 8 項要求）

| 項目 | 狀態 | 結果 |
|---|---|---|
| 1. 英文日期誤判 | 完成 | 月份轉數字再比對，並忽略 Markdown 符號；#110 重新檢查後通過 |
| 2. 關鍵數據欄位 | 完成 | 新欄位 key_numbers，程式挑選；電子報只用這一欄 |
| 3. 近似重複 | 完成 | #119 → duplicate_of #117（LINE TODAY 與 Yahoo 轉載）；#82 → duplicate_of #83（gii 轉售 TBRC 報告） |
| 4. filter_v3 | 完成 | 138 篇重跑，23 篇相關度改變（見實測紀錄） |
| 5. 內容不足 | 完成 | #7、#10、#73、#79 |
| 6. 競爭者分類 | 完成 | #124（研華）改到 Competitors；#147（Belden）在 Competitors |
| 7. 讀者評分 | 完成 | v2 試跑沒有任何 1 分，改做 summarize_v3（主要讀者、3 分最多 2 類、2 分以上最多 3 類、禁用句清單在 config），已設為 config |
| 8. review 檔主題統計 | 完成 | 各主題篇數，59 個主題中 53 個沒有已摘要報告 |

## Git

- GitHub 私人儲存庫 `acgedd/market-intel-digest`，分支 `main`。
- 內部文件（`docs/requirements/`、`docs/competition/`、`data/*.xlsx`）與 `output/` 不進 Git。部署到 Agent37 時要另外複製 `data/`。
- 品質檢查前的資料庫備份 `mir.backup-before-quality.db` 已在 2026-11-15 全部 P1 主題跑完後刪除。

## 已完成的模組（全部 354 個測試通過）

| 模組 | 做什麼 |
|---|---|
| `keywords.py` | 讀關鍵字清單、產品線錨點、排除與消歧、查詢組合規則；只取啟用 = Y |
| `db.py` | reports、activity_log；`log_activity()`；遮蔽 key；自動補新欄位（含 key_numbers、duplicate_of、content_insufficient） |
| `llm.py` | `call_haiku()`、`call_sonnet()`；structured outputs、prompt caching；記 tokens、快取、費用 |
| `prompts/` | filter_v1–v4、summarize_v1–v4（config 用 v4）；`neutralize_tags()`（prompt injection 防護） |
| `settings.py` | 讀 `config/` 的 search、extract、filter、summarize、quality 五個設定檔並驗證 |
| `search.py` | Tavily 搜尋、報告詞、重搜、排除社群網域 |
| `extract.py` | 下載網頁與 PDF；robots.txt、付費網站不連線、SSRF 防護；PDF 子程序解析與上限 |
| `filter.py` | 日期檢查；Haiku 相關度篩選（filter_v4）；`--refilter` 換 prompt 後重跑且保留摘要；產品頁一律低 |
| `summarize.py` | Sonnet 摘要（v1 / v2 / v3，config 用 v3）；主要讀者；禁用句只重寫理由；數字檢查（英文日期、Markdown）；關鍵數據挑選；競爭者分類；v2 讀者評分與格式檢查 |
| `quality.py` | `python -m mir quality`：數字重查、關鍵數據、競爭者分類、近似重複、內容不足；`newsletter_eligible()` |
| `pipeline.py` | `python -m mir run`：關鍵字 → 搜尋 → 擷取 → 日期檢查 → 篩選 → 摘要 → 品質檢查；抽樣模式（`--summarize-min-relevance`、`--summarize-max-per-topic`、`--summarize-budget`、`--max-cost`、`--max-searches`）先做品質檢查再抽樣摘要，其餘高、中標「待摘要」 |
| `review.py` | `python -m mir review`（`--manual` 產生人工抽查清單 `output/manual_spotcheck.md`）：`output/review_stage1.md`，開頭有主要讀者分布、各 P1 搜尋主題的高／中／已摘要／待摘要、「高」0 篇的主題、各主題篇數；每篇有關鍵數據、主要讀者、電子報可用與否 |

## 實測紀錄

- 第一批（MT-01、TE-01、EV-01）與整條流程（MT-08、CP-02）共 138 篇進篩選；已摘要 57 篇。
- **filter_v3 重跑 138 篇**（US$0.046）：高 18、中 32、低 42、無關 46。v2 → v3 改變 23 篇：
  - 降為低（電商、公司簡介、活動公告）：#7、#36、#41、#63、#73、#75、#116、#127。#75 是 Haiku 標成產品頁卻給中，程式依規則改低。
  - 高降中：#4、#102、#107、#108、#112、#117。中升高：#16、#86。低升中：#103（尚未摘要）。
  - 無關改低：#38、#42、#100、#129、#139。低改無關：#132。
- **品質檢查**（不花錢）：電子報可用 45 篇；排除近似重複 2、內容不足 4、相關度低 8（已摘要但被 v3 降低，摘要保留）。
- **summarize_v2 試跑 5 篇**（#4、#18、#85、#108、#147，US$0.174）：5 篇數字檢查都通過；#108 因引用句不在原文重寫一次。所有讀者都給 2 或 3 分，沒有人給 1 分；3 分都剛好 2 類。
- 2026-11-13 session 的 API 花費 US$0.220（上限 US$1）。
- **filter_v4（2026-11-14）**：v3 對 #4、#108 用「付費牆」「與產品關聯間接」降成中，和「高」第 1 條衝突。v4 明訂這些理由不能降級。只重跑 v3 判研究報告但給中或低的 16 篇（US$0.008）：#4、#6、#12、#15、#106、#108 中升高；其餘不變。#86 中升高（v3）是對的。#106 是廠商指南仍判高，依第 2 條，可再確認。
- **summarize_v3（2026-11-14）**：試跑 5 篇（US$0.180）四項條件全部符合，接著重跑其餘 41 篇（含 #103，US$0.855），46 篇全部數字檢查通過。整份重寫 8 篇（4 篇 2 分以上有 4 類、1 篇主要讀者不是 3 分、3 篇數字不在原文）；命中禁用句只重寫理由 1 篇（#19「可作為」），重寫後通過，仍命中 0 篇。
- 主要讀者分布（46 篇）：PM 21、主管 19、研發 6、業務 0。各分數：業務 3 分 1／2 分 13／1 分 32；研發 15／20／11；PM 34／12／0；主管 23／14／9。抽查 25 個引用數字全部對回原文。
- 2026-11-14 session 的 API 花費 US$1.043（上限 US$2.5）。
- **35 個 P1 主題一次執行（2026-11-15，run_id `e7dc6b90451a49ccb877e2d4590624a3`）**：Tavily 105 次（上限 200，技術類都沒有觸發重搜），新增 874 篇。擷取：全文 540、付費 85、禁止 134、失敗 115（DNS 29、SSL 憑證 19、HTTP 404 18、逾時 13）。日期：期限內 489、不明 330、太舊 55。篩選 819 篇：高 96、中 138、低 378、無關 207（US$0.324）。新報告中近似重複 49、內容不足 25。抽樣摘要 58 篇（US$1.573），整份重寫 21 次、只重寫理由 5 篇，重寫後仍有禁用句 0 篇；需人工確認 10 篇。主要讀者：主管 35、PM 19、研發 4、業務 0。待摘要：高 22、中 112，全部摘要估 US$3.6。總花費 US$1.896（上限 US$3）。
- **summarize_v4 與「高」全部摘要（2026-11-15）**：9 篇超字用 v4 重新摘要，8 篇通過、#795 仍 261 字；#699 的「18」是模型從目錄章節數出的家數（原文沒寫），v4 重新摘要後通過。剩下 22 篇「高」全部摘要，22 篇通過。這 32 篇主要讀者：主管 17、PM 13、研發 2。花費 US$0.672（上限 US$1.5），Tavily 0 次。
- 「高」0 篇的 P1 主題 11 個：MT-09 與 EV-01 到 EV-08（展會頁多判低）、CP-04、CP-06。
- 新報告「高」96 篇中 53 篇只有搜尋摘要（mordorintelligence 13、dataintelo 9、grandviewresearch 7、marketsandmarkets 6 等付費網站）。

## 下一步

1. 使用者填 `output/manual_spotcheck.md`（10 篇人工抽查）；決定 #795（v4 重寫後仍 261 字）怎麼處理。
2. 階段 2：Q2 資料來源確認後，全部主題再跑一次，待摘要的「中」112 篇一起補摘要。
3. 進階段 2（儀表板、四份電子報、上傳、匯出、登入、PWA、部署、排程）。

## 可考慮的改進（未做）

- 業務從來不是主要讀者，PM 從來沒有 1 分：目前報告多是市場與法規，缺少客戶專案與標案類來源；階段 2 擴大搜尋主題後再看分布。
- 數字檢查只比對阿拉伯數字，中文寫的數字（例如「七項」）不會被檢查（已知限制，未修）。
- 關鍵數據的「市場規模」與「金額」靠原句是否有 market、size 等字判斷，#83 的市場數字被標成金額。
- summarize 的 system prompt 約 2,100 tokens（v2 更長），主要花費在 thinking 與輸出。可試 effort low。
- 擷取逾時 20 秒有 5 篇失敗，可考慮調高，或在排程中重試。

## 階段 2 再做（已決定）

- `--retry-failed` 放進排程：只重試逾時、5xx、連線錯誤；同一篇最多 3 次，超過標「永久失敗」。
- 儀表板上「只有摘要」、「需人工確認」、「近似重複」、「內容不足」要明顯標示。

## 待 client 確認

- Q1 整理人實際每月花幾小時（效益分數依據）。
- Q2 資料來源是否同意（路線圖第 6 節）；見下方風險「高相關報告很多只有摘要」。
- Q3 展會類報告歸到哪個子資料夾（目前先放 Market Trend，註記「待確認 Q3」，改 `config/summarize.toml` 即可）。
- Q4「建議補充競爭者」14 家是否納入（納入後競爭者別名也會跟著 Excel 更新）。
- 付費網站、轉售網站、轉載網站清單（`config/extract.toml`、`config/quality.toml`）由 client 自行增減。

## 已知風險

- **高相關報告很多只有摘要**：第一批篩選時「高」11 篇裡有 8 篇只有搜尋摘要（付費或被擋）；加上整條流程後，「高」22 篇中 10 篇只有摘要（filter_v2 時的統計）。討論 Q2 資料來源時使用。
  - 「高」只有摘要的 10 篇：dataintelo.com 3（付費）、marketsandmarkets.com 1（付費）、giiresearch.com 1（付費）、factmr.com 1（付費）、sciencedirect.com 1（禁止）、takepoint.co 1（禁止）、dataguard.com 1（失敗）、enisa.europa.eu 1（失敗）。
  - 全部報告中最常被擋或付費的網站（篇數；括號內為高或中相關篇數）：cn.gii.tw 付費 10（0）、dataintelo.com 付費 4（4）、marketsandmarkets.com 付費 2（2）、mordorintelligence.com 付費 2（0）、come-star.com 禁止 2（0）、tavily.com 失敗 2（0）；以下各 1 篇：takepoint.co 禁止（1）、sciencedirect.com 禁止（1）、grandviewresearch.com 付費（1）、giiresearch.com 付費（1）、factmr.com 付費（1）、globenewswire.com 禁止（1）、ieeexplore.ieee.org 失敗（1）、indexbox.io 失敗（1）、we-conect.com 失敗（1）、bhp.com.tw 失敗（1）。
- 59 個主題中 26 個還沒有已摘要報告（依摘要的主要主題算；P2 主題還沒搜尋）。
- 摘要字數：v3 有 9 篇重寫後仍超過 250 字；改 summarize_v4（要求 230 字）重新摘要後剩 #795（261 字），新摘要的 22 篇只有 1 篇第一次超字、重寫後通過。
- 規則第 12 條：機密資訊與未授權第三方內容不得輸入未經公司核准的外部 AI。使用者表示 Claude 可用；內部購買報告上傳前仍要小心。
- 投稿資格：作品須由投稿者本人或團隊完成，由 client 自行處理。
- Tavily 免費額度：目前約用掉 123 次（本月）。全部 59 個主題跑一次約 180 次以上，要注意每月上限。
- SSRF 防護尚未防 DNS rebinding（檢查與連線之間 IP 被換掉）。部署到 Agent37 前處理。
- PDF 子程序沒有作業系統層級的記憶體上限（Windows 需要 Job Object）；目前靠解壓上限與逾時保護。
