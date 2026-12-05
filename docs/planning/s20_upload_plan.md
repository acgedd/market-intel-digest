# s20 上傳頁 計畫

狀態：2026-12-05 完成（本機，未 push、未部署），見最後「完成紀錄」。使用者 2026-12-05 確認例子、D1–D17、API 合約。

開發方法：AI x BDD（CLAUDE.md「開發方法」）。例子在 `docs/features/s20_upload.feature`，每個情境有編號 U-xx。

## 目標

整理人在「上傳」頁上傳公司內部購買的產業報告（PDF、PowerPoint、Word、Excel）。系統取出文字，像自動蒐集的報告一樣做相關度判斷、摘要、分類、讀者建議，然後出現在「挑選與歸類」。這類報告在每個地方都標「內部購買，僅限內部使用」，文件庫固定是 Internal Insight。

完成標準（PROMPTS s20）：上傳後出現在報告清單；Confidential 的測試通過。

## 規格來源

- 需求規格書第 4.1 節「手動加入內部購買報告」、第 4.4 節「內部購買報告的特別處理」、第 4.5 節「內部購買報告在電子報中的處理」。
- 路線圖 v2 第 7 節「上傳」列；PROMPTS s20。
- 硬性規則 1、2、3、8。

## 使用者的決定（2026-12-05）

1. 支援 Excel（規格書有寫，路線圖原本沒寫）。
2. 原始檔不留：只取出文字送去摘要，原始檔處理完馬上刪。原始檔由 client 自己放 SharePoint。
3. 沒有原文連結：顯示「內部購買（無公開連結）」；上傳時可以選填 SharePoint 連結。
4. 擋 Confidential：表單一定要勾「確認不是 Confidential」。另外由程式（不是 AI）檢查檔名和文件屬性，有 Confidential 或「機密」就拒絕，內容不存、不記錄。
5. 購買的報告可以送 Claude 摘要。上傳時要填授權範圍。報告自動標「僅限內部」、歸 Internal Insight，電子報上加標示。
6. 檔案大小上限 75 MB；PDF 沿用 300 頁上限。

## 和規格書不一樣的地方

| 規格書 | 這次的做法 | 原因 |
|---|---|---|
| 4.4「內部購買報告的原始檔案一律保存」 | 系統不存原檔，原檔由 client 放在 SharePoint | 決定 2。SharePoint 本來就是 client 手動上傳（DECISIONS 2026-11-11），所以原檔還是有保存，只是存在 SharePoint |
| 4.5「不得附上可轉寄給外部的連結」 | 電子報只放 SharePoint 連結（要有權限才打得開）；沒填就寫「內部購買（無公開連結）」 | SharePoint 連結要登入公司帳號才能打開，不算對外連結 |

## Claude 的建議（小決定，請使用者確認或修改）

| # | 選擇 | 建議 | 原因 |
|---|---|---|---|
| D1 | 上傳後怎麼處理 | 存好文字就回應「處理中」，摘要在背景跑（和「立即執行一次」一樣開子程序）。上傳頁下方列出最近上傳，處理中時每 5 秒更新 | 摘要要 30–60 秒，網頁不能一直等 |
| D2 | 同時處理幾份 | 一次一份；有一份還在處理時再上傳，回「上一份還在處理，請稍候」 | 簡單，也不會同時花很多錢 |
| D3 | AI 判斷相關度「低」 | 仍然摘要，也可以放進電子報；畫面標出「AI 判斷相關度低」 | client 特地上傳，代表他覺得有用；相關度只當參考 |
| D4 | 發布日期 | 必填、不能是未來；不因為太舊而排除 | 同 D3 |
| D5 | 同一份檔案上傳兩次 | 檔案內容完全相同就拒絕，告訴是哪一篇（#編號）；文字很像但檔案不同的，照現有「近似重複」規則標記 | 避免重複花錢 |
| D6 | 不收的檔案 | 舊格式 .doc、.ppt、.xls（提示「請另存成 .docx、.pptx、.xlsx」）；含巨集的 .docm、.pptm、.xlsm；有密碼或加密的檔；副檔名和內容不符的檔 | 安全，也避免解析失敗 |
| D7 | 各格式讀哪些文字 | PowerPoint：投影片文字、表格、備忘稿；Word：內文、表格、頁首頁尾；Excel：看得到的工作表的儲存格值（不讀隱藏工作表、公式算式） | 數字檢查需要表格裡的數字 |
| D8 | 抽不到文字 | 少於 200 字（例如掃描成圖片的 PDF）就拒絕，說明「目前不支援掃描檔」 | 沿用 `extract.toml` 的 `min_text_chars`；不做 OCR |
| D9 | 上傳前的檢查 | 伺服器要有 AI key、本月沒超過 AI 上限，否則拒絕上傳、什麼都不存 | 不會留下一篇永遠沒摘要的報告；不需要 `MIR_SCHEDULER` |
| D10 | 處理途中失敗 | 報告留著，標「待摘要」，上傳清單和即時動態顯示失敗原因；下次每週排程自動補做 | 硬性規則 8；不用多做「重試」按鈕 |
| D11 | 文件屬性檢查哪些欄位 | Office：標題、主旨、關鍵字、類別、註解、自訂屬性、敏感度標籤（MSIP_Label）名稱；PDF：Title、Subject、Keywords。大小寫不分，找「confidential」和「機密」（「極機密」也算） | 不讀內文：很多購買報告每頁頁尾都有「Confidential」字樣，讀內文會全部擋掉 |
| D12 | 被擋下時說什麼 | 告訴是「檔名」還是「文件屬性（哪個欄位）」，不顯示內容；動態紀錄只記「拒絕：標示機密」，不記檔名 | 使用者知道怎麼處理；紀錄不留機密資訊 |
| D13 | 授權範圍、SharePoint 連結 | 授權範圍必填，文字，最多 500 字。SharePoint 連結選填，只接受 `https://` 而且網域是 `sharepoint.com` | 授權範圍是規格書要的；限定網域避免放成公開連結 |
| D14 | 標示文字 | 挑選頁、詳細頁、匯出、電子報一律「內部購買，僅限內部使用」（現在電子報寫「僅限內部使用」，改成這個）；匯出的 .md 檔名前面加「[內部購買]」；metadata.csv 加「來源類型」「授權範圍」兩欄 | 規格書 4.4、4.5 |
| D15 | 存什麼 | 取出的文字存資料庫（數字檢查和原文對照要用），API 不回傳全文，匯出不含全文（和現在一樣）。原檔只在記憶體和暫存檔，處理完（不論成功失敗）立刻刪 | 決定 2 |
| D16 | 上傳 API 的格式 | 用 multipart 表單（新增套件 `python-multipart`，鎖版本）。這是第一個不是 JSON 的寫入路由；其他檢查照舊（登入、同源、`X-MIR-Request`、寫入鎖、動態紀錄） | 標準做法；只有這條路由例外 |
| D17 | Office 檔的炸彈防護 | .docx、.pptx、.xlsx 其實是 zip：解壓後總大小上限 300 MB、檔案數上限 5,000，超過就拒絕；XML 用安全的解析方式 | 小檔解壓成幾 GB 會把伺服器弄掛 |

## 架構

- 後端：
  - 新模組 `src/mir/upload.py`：檢查檔案（大小、格式、Confidential、炸彈）、抽文字（PDF 用現有的 `parse_pdf_isolated`；新增 `python-pptx`、`python-docx`；Excel 用已有的 `openpyxl`）、建報告。
  - 報告欄位：`source_type = "upload"`，`url = "upload://<內容雜湊>"`（`url` 欄位必須唯一），`internal_only = true`，`library = "Internal Insight"`。新增可為空的欄位 `license_scope`（授權範圍）、`sharepoint_url`、`upload_status`、`upload_error`。
  - 背景處理：新命令 `python -m mir process-upload --id N`（子程序），跑相關度判斷、摘要、品質檢查，每一步寫動態紀錄。
  - 新路由：`POST /api/uploads`（multipart）、`GET /api/uploads`（最近上傳與狀態）。`tests/test_api.py` 的寫入路由清單要更新。
  - `newsletter_eligible()`：上傳的報告不看相關度（D3）。標示文字改成 D14。
  - 匯出：檔名前綴與兩個新欄位（D14）。
  - 要確認：每週排程補摘要時，也會補做上傳報告還沒做的相關度判斷（D10）。
- 前端：
  - 選單「上傳」改成可以點；新頁 `UploadPage`：表單（檔案、標題、發布單位、發布日期、授權範圍、SharePoint 連結、確認不是 Confidential）、最近上傳清單。
  - 詳細頁：來源類型「內部購買」、授權範圍；沒有連結時顯示「內部購買（無公開連結）」。
  - 挑選頁標籤從「僅限內部使用」改成「內部購買，僅限內部使用」。
- 部署：新套件要加進 `requirements.txt` 並鎖版本；`pip-audit` 檢查。Agent37 前面的代理可能有上傳大小上限（不知道），部署後用約 70 MB 的檔案實測一次。

## API 合約（經理定，2026-12-05 使用者核准；worker 不能改）

- `POST /api/uploads`（multipart/form-data）。欄位：`file`、`title`、`publisher`、`published_at`（`YYYY-MM-DD`）、`license_scope`、`sharepoint_url`（選填）、`confirm_not_confidential`（值為 `"true"`）。
  - 依序 `require_session`、`require_same_origin`（含 `X-MIR-Request: 1`）。不套 `require_json`（全站唯一例外，只有這條）。
  - 成功：202 `{"id": <report_id>, "upload_status": "processing"}`。
  - 錯誤一律 `{"detail": "<中文訊息>", "code": "<代碼>"}`：
    - 413 `too_large`
    - 415 `unsupported_type`、`old_format`、`macro`、`type_mismatch`
    - 422 `missing_field`、`invalid_field`、`future_date`、`not_confirmed`、`bad_sharepoint_url`、`confidential_filename`、`confidential_property`、`encrypted`、`bad_structure`、`too_many_pages`、`no_text`、`empty`
    - 409 `duplicate`（另帶 `"report_id": <int>`）、`busy`
    - 429 `monthly_budget`
    - 501 `no_ai_key`
  - 檢查順序：登入 → 同源 → AI key（501）→ 每月上限（429）→ 是否有處理中（409 busy）→ 表單欄位與勾選（422）→ 大小（413，串流讀取，超過就停）→ 副檔名與內容（415）→ Confidential 檔名、屬性（422）→ 結構、加密、頁數、文字（422）→ 重複（409）→ 建報告、開背景處理（202）。
  - 被 Confidential 擋下：不建報告、不存內容；動態紀錄只寫「拒絕：標示機密」（不含檔名、屬性內容）。
- `GET /api/uploads`（要登入）：最近 20 筆上傳，新的在前。`{"items": [{"id", "title", "uploaded_at", "upload_status", "upload_error"}]}`；`upload_status` 為 `processing`、`done`、`failed`；`uploaded_at` 用 `iso_utc`。
- 報告詳細（`/api/reports/{id}`）與挑選清單每篇多回傳 `source_type`、`license_scope`、`sharepoint_url`。標示文字統一「內部購買，僅限內部使用」。
- 報告欄位：`source_type = "upload"`、`url = "upload://<sha256>"`、`content_hash` = 原檔 sha256、`internal_only = true`、`library = "Internal Insight"`；新增可為空的欄位 `license_scope`、`sharepoint_url`、`upload_status`、`upload_error`、`uploaded_at`。
- 背景處理：`python -m mir process-upload --id N` 子程序（相關度判斷 → 摘要 → 品質檢查，每步寫動態紀錄）。API 透過 `app.state` 上可替換的 runner 啟動；pytest 換成同步執行並用 FakeClient。
- e2e 的假 AI：環境變數 `MIR_FAKE_AI=1` 讓 `llm.py` 回固定的假結果。必須同時符合：`ANTHROPIC_API_KEY` 是空的、`MIR_DB_PATH` 在系統暫存資料夾、沒有設 `MIR_WEB_DIST`（不是正式模式）；不符合就拒絕啟動並說明原因。`MIR_FAKE_AI` 時只有上傳路由的 AI key 檢查（501）視為通過；電子報、英文版、立即執行一次的 501 照舊（e2e newsletter.spec 依賴這點）。

## 工作分配（使用者確認後）

照 CLAUDE.md 硬性規則 9：經理 Claude 只分配、審查、merge；worker 用 Sonnet，各自在 worktree；最多同時 3 個。

| 步驟 | 誰 | 做什麼 | 估時 |
|---|---|---|---|
| 1 | 經理 | 使用者確認例子與 D1–D17 | 等使用者 |
| 2 | QA worker | 照 `.feature` 寫測試：pytest（API 層，資安與邊界）、Playwright e2e（主要流程）；測試名稱帶 U-xx；另寫「每個編號都有測試」的檢查。寫完應全部失敗，經理確認後鎖住 | 半天到一天 |
| 3 | RD worker（後端） | `upload.py`、路由、背景處理、資料庫欄位、電子報與匯出改動，直到後端測試全過（最多 5 輪） | 一天 |
| 4 | RD worker（前端） | 上傳頁、選單、詳細頁與標籤，直到 Vitest 與 e2e 全過（最多 5 輪） | 半天到一天 |
| 5 | reviewer、security-reviewer | 唯讀審查；用 `git diff` 確認 QA 的測試檔沒被改 | 半天 |
| 6 | 經理 | 情境編號對測試的對照表寫進本文件最後；更新 STATUS、ROADMAP | 一小時 |
| 7 | 使用者同意後 | 用一份真的購買報告實測（約 US$0.05）；部署到 Agent37（連線前先問） | 半天 |

pytest、Vitest、e2e 要一個跑完再跑下一個。

## 花費

- 開發與測試：不花錢（測試用假檔案與假 AI client；e2e 的 AI key 強制為空）。
- 實測：一份真檔約 US$0.05，先問使用者。

## 不做

- OCR（掃描成圖片的 PDF）。
- 系統自動上傳到 SharePoint（DECISIONS 2026-11-11：client 手動上傳）。
- Confidential 的特別報告通知（規格書 4.5，不在 s20）。
- 刪除已上傳的報告（報告一律不刪，和自動蒐集的一樣）。

## 完成紀錄

2026-12-05 完成，`feat/s20` merge 進 main（fast-forward 到 `5bb1dc7`，未 push）。

過程：QA 測試鎖在 `823ecf8`（前身 `4f142da`）；RD-front `bc9fefe`；RD-back 5 輪審查修正（`b1f4b35`、`2b05729`、`8f0f977`、`2fc2bdc`、`0924192`）；merge `aaa2a9d`。merge 後第一次跑 e2e 找到 3 個問題，修在 `d86c00d`、`5bb1dc7`：

1. `MIR_FAKE_AI` 的假相關度回「中」卻沒有主題 ID，相關度判斷一定失敗。改回「低」（D3：上傳的報告照樣摘要）。
2. 上傳處理完會對所有報告重跑品質檢查，改到別篇（e2e 的假報告被標成內容不足）。使用者決定：`run_quality(only_ids=[上傳那篇])` 只寫這一篇；近似重複仍和全部報告比對；其他報告等每週流程。新增 `tests/test_quality.py::test_only_ids_changes_only_those_reports_but_compares_against_all`。
3. 鎖住的測試改了兩處（使用者同意）：U-01 e2e 的文件庫選單接受「自動（Internal Insight）」（s21 的做法，選單裡不能有 Public source）；`tests/e2e_seed.py` 四種格式的測試檔改成不同內容（原本重疊 98–99%，後上傳的被正確標成近似重複而隱藏）。其他判斷沒放寬。

測試數字（一次只跑一種）：pytest 36 個檔 2,330 passed、2 skipped（真實關鍵字檔；Linux 記憶體上限）；Vitest 459 passed；`npm audit` 0；build 成功；e2e（Chromium、WebKit）60 passed、1 skipped。WebKit 的 `curate-filters`「typing a domain…」偶爾因換頁中斷的請求失敗（s21 的舊測試，重跑 5 次 15/15 通過），記為不穩定。

### 情境編號對測試

| 情境 | pytest | 前端單元測試（Vitest） | e2e |
|---|---|---|---|
| U-01 四種格式 | test_upload_api | UploadPage、CuratePage | upload.spec（pdf、pptx、docx、xlsx） |
| U-02 表格、備忘稿的數字 | test_upload | | |
| U-03 詳細頁標示 | test_curate_api | ReportDetailUpload、badges | upload.spec |
| U-04 SharePoint 連結 | | ReportDetailUpload | upload.spec |
| U-05 不能移到 Public source | test_upload_api | | |
| U-06 匯出 | test_upload | | |
| U-07 電子報 | test_upload | | |
| U-08 相關度低仍處理 | test_upload | UploadPage.fixes | |
| U-09 檔名機密 | test_upload_api | UploadPage | |
| U-10 屬性機密 | test_upload_api | | |
| U-11 內文有 Confidential | test_upload_api | | |
| U-12 沒勾確認 | test_upload_api | UploadPage | upload.spec |
| U-13 紀錄不留機密 | test_upload_api | | |
| U-14 必填欄位 | test_upload_api | UploadPage | upload.spec |
| U-15 未來日期 | test_upload_api | UploadPage | |
| U-16 授權範圍太長 | test_upload_api | UploadPage | |
| U-17 SharePoint 網址 | test_upload_api | UploadPage | |
| U-18 超過 75 MB | test_upload_api | UploadPage | |
| U-19 75 MB 以內 | test_upload_api | | |
| U-20 不支援格式 | test_upload_api | UploadPage | |
| U-21 副檔名不符 | test_upload_api | | |
| U-22 加密 | test_upload_api | | |
| U-23 壓縮炸彈 | test_upload_api | | |
| U-24 超過 300 頁 | test_upload_api | | |
| U-25 抽不到文字 | test_upload_api | | |
| U-26 空檔案 | test_upload_api | | |
| U-27 重複上傳 | test_upload_api | UploadPage | |
| U-28 奇怪檔名 | test_upload_api | | |
| U-29 上一份處理中 | test_upload_api | UploadPage | |
| U-30 沒有 AI key | test_upload_api | UploadPage | |
| U-31 本月上限 | test_upload_api | UploadPage | |
| U-32 處理途中失敗 | test_upload_api | | |
| U-33 原檔不留 | test_upload_api | | |
| U-34 最近上傳清單 | test_upload_api | UploadPage | upload.spec |
| U-35 沒登入 | test_upload_api | | |
| U-36 跨站請求 | test_upload_api | | |
| U-37 讀不到全文 | test_upload_api | | |
| U-38 每次都有紀錄 | test_upload_api | | |
| U-39 選單可點 | | UploadPage、Sidebar | upload.spec |

`tests/test_s20_coverage.py` 檢查每個編號都有測試。另有 RD 與審查加的資安測試：`test_upload_hardening.py`、`test_upload_fixes.py`、`test_upload_final.py`、`test_upload_round4.py`、`test_upload_round5.py`。

### API 合約補充

- 503 `worker_unavailable`：抽文字的子程序（`upload_worker.run_isolated`）啟動失敗。
- `config/upload.toml`：`max_file_mb` 75、`max_unzipped_mb` 300、`form_slack_mb` 2、`max_zip_entries` 5000、`max_central_dir_kb` 5120、`max_license_chars` 500、`max_title_chars` 500、`max_publisher_chars` 200、`stale_processing_hours` 2、`isolated_timeout_seconds` 60、`isolated_max_memory_mb` 1024（只有 Linux）、`max_extracted_chars` 5,000,000、`max_office_cells` 5,000,000。
- 新欄位 `reports.processing_started_at`（部署前 `python -m mir.api migrate`）。

### 已知風險（不修）

- XMP 裡用 XML 註解或標籤把字眼切開（例如 `Confi<!-- -->dential`）會漏查；只有故意造假才會發生。以後動到這段：搜尋前移除註解、PI、標籤，有 `<!DOCTYPE`／`<!ENTITY` 就拒絕。
- 約 170 萬個空段落的 Word 會跑滿 60 秒逾時，期間其他上傳回 409。
- Windows 的子程序沒有記憶體上限（只有逾時）；記憶體上限的測試只在 Linux 跑，還沒在 Linux 跑過。
- 前端 5 個 low（原寫「6 個」，翻遍文件與歷史只找到這 5 個）已在 UI 深色改版修掉（commit 由經理補）：重複錯誤訊息、換檔後舊錯誤沒清、501／503 也出現「確認沒送出」、狀態文字 live region、日期「今天」邊界（改用台灣時間並有測試）。另外「對照省略」用字也改了：上傳報告有 SharePoint 連結寫「請看 SharePoint 上的原檔」，沒有寫「內部購買報告，沒有公開原文」（後端 `routes_reports.omitted_reason()` 依報告決定，前端照顯示）。測試名稱以 `s20-low-N`、`omit-wording` 開頭。

### 還沒做（要先問使用者）

- push、用一份真的購買報告實測（約 US$0.05）、部署到 Agent37（先 migrate；用約 70 MB 的檔測代理的大小上限與逾時）。
