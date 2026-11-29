# 階段 2 第一步：s16 後端 API 計畫

最後更新：2026-11-25。狀態：使用者已確認第 9 節（答案寫在第 9 節）並加了 4 項補充（第 10 節），開始實作 A1–A5。前面各節和第 9、10 節不一致時，以第 9、10 節為準。

範圍：用 FastAPI 提供登入、報告清單、報告詳細、動態紀錄清單、動態紀錄即時推送（Server-Sent Events，伺服器單向推送給瀏覽器的連線）。這一步**只做讀取**：除了登入、登出，不提供任何會改報告或動態紀錄的 API。前端是下一步（s17）。

路線圖 v2 的依據：第 8 節技術清單（FastAPI、Server-Sent Events、帳號密碼登入）、硬性規則 6（儀表板必須登入，沙盒網址是公開的）。這份計畫**沒有用到路線圖以外的服務或付費工具**。

---

## 1. API 清單

共同規則：

- 所有路徑都在 `/api/` 底下。除了 `GET /api/health` 和 `POST /api/auth/login`，其他都要登入，沒登入回 `401`。
- 回傳都是 JSON（SSE 除外）。時間一律 ISO 8601 加 `Z`（UTC），前端再換成台灣時間。資料庫存的是 UTC。
- 分頁參數：`page`（從 1 開始，預設 1）、`page_size`（預設 20，最大 100）。回傳 `{"items": [...], "page", "page_size", "total"}`。
- 參數錯誤（例如 `page_size=1000`、日期格式不對、相關度不是 高／中／低／無關）回 `422`，訊息說明哪個參數錯。
- 錯誤一律回 `{"detail": "..."}`，不回 Python 錯誤堆疊。

### 1.1 健康檢查

| 方法 | 路徑 | 登入 | 回傳 |
|---|---|---|---|
| GET | `/api/health` | 不用 | `{"ok": true}`。不回版本、路徑、資料庫狀態，避免洩漏資訊 |

### 1.2 登入、登出

| 方法 | 路徑 | 參數 | 成功 | 失敗 |
|---|---|---|---|---|
| POST | `/api/auth/login` | JSON `{"username", "password"}` | `204`，並設定登入 cookie | 帳號或密碼錯：`401`，訊息一律「帳號或密碼錯誤」（不透露是哪個錯）。失敗太多次：`429`，附 `Retry-After` 秒數 |
| POST | `/api/auth/logout` | 無 | `204`，伺服器刪除這個登入狀態並清掉 cookie | 沒登入也回 `204` |
| GET | `/api/auth/me` | 無 | `{"username", "expires_at"}` | `401` |

### 1.3 報告清單

`GET /api/reports`

| 參數 | 說明 |
|---|---|
| `topic` | 主題 ID，例如 `MT-08`。比對搜尋主題 `keyword_id` 或篩選主題 `topic_ids` 任一個 |
| `source` | 來源網域，例如 `marketsandmarkets.com`（含子網域） |
| `relevance` | 可重複：`高`、`中`、`低`、`無關` |
| `primary_reader` | `業務`、`研發`、`PM`、`主管` |
| `category` | 子資料夾：`Market Trend`、`Competitors`、`Technology`、`Exhibition` |
| `date_from`、`date_to` | `YYYY-MM-DD`，包含當天 |
| `date_field` | `published`（發布日期，預設）或 `found`（系統找到的時間） |
| `summarized` | `true` 只看已摘要；`false` 只看未摘要；不給就全部 |
| `include_hidden` | 預設 `false`：隱藏「排除」（excluded）、近似重複（duplicate_of 有值）、內容不足。`true` 全部顯示 |
| `page`、`page_size` | 分頁 |

排序：系統找到的時間新到舊（路線圖第 7 節「依時間排列」）。發布日期不明的報告在 `date_field=published` 篩選日期時不會出現（回傳的 `total` 照實計算）。

每一筆回傳：

| 欄位 | 來源 |
|---|---|
| `id`、`title`、`url`、`source_domain` | reports 同名欄位 |
| `published_at`、`found_at` | `published_at`、`created_at` |
| `keyword_id`、`topic_ids`（清單） | 同名欄位，`topic_ids` 拆成清單 |
| `relevance_level`、`report_type` | 同名欄位 |
| `primary_reader` | 同名欄位 |
| `library`、`category`、`subcategory` | 同名欄位 |
| `summary_preview` | 摘要前 120 字（沒有摘要就是 null） |
| `snippet_only` | `summary_basis` 是 `snippet_only` 時為 true（「僅依搜尋摘要」） |
| `needs_review` | `summary_check` 是 `needs_review` |
| `summary_pending`、`duplicate_of`、`content_insufficient`、`status` | 同名欄位（儀表板要明顯標示） |
| `newsletter_eligible` | `quality.newsletter_eligible()` 的結果 |

另外一個給下拉選單用的端點：

`GET /api/reports/filters` → `{"topics": [{"id","name_zh"}], "sources": [{"domain","count"}], "categories": [...], "readers": [...], "relevance_levels": [...]}`。主題名稱來自關鍵字 Excel（讀不到 Excel 時只回 ID，並在回傳加 `warning`，不靜默略過）。

### 1.4 報告詳細

`GET /api/reports/{id}`（找不到回 `404`）

清單的全部欄位，再加上：

| 欄位 | 說明 |
|---|---|
| `summary` | 摘要全文；僅依搜尋摘要時前面有「【僅依搜尋摘要】」（資料庫原樣） |
| `snippet_only` | 同清單，前端用來顯示明顯標記 |
| `key_points` | 重點清單 |
| `key_numbers` | 關鍵數據：`[{"type", "value", "quote"}]`，`quote` 是原文句子（電子報只用這一欄） |
| `cited_numbers` | AI 引用的全部數字與原句：`[{"number", "quote"}]` |
| `relevance_reason`、`filter_basis`、`report_type` | AI 判斷相關度的原因、依據全文或只有摘要、報告類型 |
| `readers` | `[{"reader", "score", "reason"}]`，四類讀者都在 |
| `primary_reader`、`reader_reason_flag` | 主要讀者；理由還有禁用句時的標記 |
| `summary_check`、`summary_check_note` | 數字檢查結果與原因 |
| `category_note` | 分類註記 |
| `duplicate_of`、`duplicate_reason` | 近似重複時指向保留的那篇 |
| `extract_status`、`extract_error` | 擷取結果（付費、禁止、失敗的原因） |
| `final_url` | 轉址後的網址 |
| `summarized_at`、`summary_prompt_version`、`filter_prompt_version` | 追溯用 |

**不回傳** `extracted_text`（全文）：儀表板用不到，而且全文是別人的內容，只在系統內部做數字檢查。需要時看原文連結。

### 1.5 動態紀錄清單

`GET /api/activity`

| 參數 | 說明 |
|---|---|
| `run_id` | 只看某次執行 |
| `step` | 步驟名稱，例如 `filter`、`summarize` |
| `status` | `ok` 或 `error` |
| `keyword_id` | 關鍵字 ID |
| `before_id` | 往前翻頁用：只回 id 小於這個值的紀錄 |
| `page`、`page_size` | 分頁 |

排序：新到舊（id 大到小）。每一筆回傳 activity_log 的全部欄位：`id`、`created_at`、`run_id`、`step`、`keyword_id`、`source`、`result_count`、`kept_count`、`reason`、`input_tokens`、`output_tokens`、`cache_read_tokens`、`cache_write_tokens`、`cost_usd`、`status`、`error`。`reason`、`error` 寫入時已經遮蔽過 key，API 回傳前再遮蔽一次（`db.redact()`）。

另外：`GET /api/activity/runs` → 最近 20 次執行 `[{"run_id", "started_at", "ended_at", "rows", "errors", "cost_usd"}]`，給即時動態頁選執行用。

### 1.6 動態紀錄即時推送（SSE）

`GET /api/activity/stream`

| 參數 | 說明 |
|---|---|
| `after_id` | 從這個 id 之後開始推。不給就從「現在最新的一筆」之後開始 |
| 標頭 `Last-Event-ID` | 斷線重連時瀏覽器自動帶上，優先於 `after_id` |
| `run_id` | 只推某次執行（可不給） |

回傳 `Content-Type: text/event-stream`，每筆新紀錄一個事件：

```text
id: 5104
event: activity
data: {"id":5104,"created_at":"2026-11-25T11:02:03Z","step":"filter",...}
```

每 15 秒送一行註解 `: keepalive`，避免中間的代理伺服器把閒置連線切掉。沒登入回 `401`（不建立串流）。登入過期後，下一次檢查時送 `event: logout` 然後結束連線。

---

## 2. 即時推送的做法

### 2.1 API 怎麼知道有新紀錄

`python -m mir run` 和 API 是兩個不同的程序，沒有共用記憶體，所以 API 用**輪詢資料庫**：

1. 每條 SSE 連線記住「已經送到哪個 id」（`last_id`）。
2. 每 1 秒查一次 `SELECT ... FROM activity_log WHERE id > :last_id ORDER BY id LIMIT 200`，有新資料就逐筆送出，更新 `last_id`。
3. `activity_log.id` 是主鍵，這個查詢走主鍵索引，每次只讀新的幾筆，很便宜。
4. 一次最多 200 筆；積很多時下一輪繼續送，不會一次塞爆。
5. 斷線重連時瀏覽器帶 `Last-Event-ID`，從斷掉的地方接著送，不漏也不重複。

為什麼不用其他方式：檔案監看、資料庫觸發通知（SQLite 沒有跨程序通知）、訊息佇列（要多裝服務，路線圖沒有）。client 只有一個人，輪詢 1 秒完全夠用。

### 2.2 兩個程序同時讀寫 SQLite，怎麼避免鎖住

- 資料庫已經是 **WAL 模式**（`db.get_engine()` 設定的，實測 `journal_mode = wal`）。WAL 模式下，讀的人不會被寫的人擋，寫的人也不會被讀的人擋；同一時間只能有一個寫入者。
- API 對 mir.db **只讀**：每次查詢開一個短交易，查完立刻關，不長時間佔住。
- pipeline 的 `log_activity()` 每寫一筆就 commit，所以 API 下一輪輪詢就看得到。
- **已知情況（不擋 API）**：品質檢查（`run_quality`）把整個檢查包在一個寫入交易裡，跑 2–3 分鐘，它的動態紀錄是交易結束後才一次寫入。所以即時動態頁在品質檢查期間會停 2–3 分鐘，然後一次跳出很多筆。這不影響 API 讀取，不需要先改階段 1 程式；之後若要更即時，再把品質檢查拆成小交易（另外提）。
- 因為 mir.db 在品質檢查期間有長時間的寫入鎖，**登入狀態不放 mir.db**，放另一個 SQLite 檔 `data/auth.db`（見第 3 節）。這樣登入、登出不會因為 pipeline 正在寫而失敗。
- 每個連線設 `busy_timeout`（SQLite 等鎖的時間），API 只對 auth.db 寫入，等不到鎖時回 `503`「系統忙碌，請稍後再試」並寫進錯誤紀錄，不靜默失敗。
- 同時最多 5 條 SSE 連線（一個人開幾個分頁就夠），超過回 `429`，避免輪詢查詢堆積。

---

## 3. 登入的做法

### 3.1 帳號與密碼

- 只有一個帳號。`.env` 新增：

```text
MIR_ADMIN_USERNAME=client 自訂的帳號
MIR_ADMIN_PASSWORD_HASH=scrypt$...（雜湊，不是密碼本身）
MIR_SESSION_PEPPER=隨機 32 bytes（加在登入 token 雜湊裡）
COOKIE_SECURE=true（本機 http 開發時才設 false）
```

（最後版本的欄位清單見第 10 節。）

- 密碼雜湊（把密碼變成無法反推的字串）用 Python 內建的 `hashlib.scrypt`，每個密碼有自己的隨機鹽（salt），參數 n=2^15、r=8、p=1。不需要裝新套件。
- 新增指令 `python -m mir.api hash-password`：用 `getpass` 讓人輸入兩次密碼（畫面不顯示），印出雜湊字串給人貼進 `.env`。程式不寫 `.env`、不印密碼、不記錄密碼。
- 啟動 API 時檢查：`.env` 沒設帳號、雜湊或 pepper，或雜湊格式不對 → API 拒絕啟動並說明缺哪個（不允許「沒設密碼就開放」）。
- 比對用固定時間比較（`hmac.compare_digest`），帳號錯也照樣算一次雜湊，避免從回應時間猜出帳號對不對。
- `.env.example` 加上這幾個欄位的空白範本與說明。

### 3.2 登入狀態怎麼保存

- 登入成功時產生一個隨機 token（`secrets.token_urlsafe(32)`），放在 cookie 給瀏覽器。
- 伺服器只存 token 的雜湊（HMAC-SHA256，加上 `.env` 的 pepper），存在 `data/auth.db` 的 `sessions` 表。就算 auth.db 外洩，也拿不到能用的 token。
- cookie 設定：`HttpOnly`（網頁 JavaScript 讀不到）、`SameSite=Strict`（別的網站不能帶著它發請求）、`Path=/`、`Secure`（只走 HTTPS；本機 http 開發由 `MIR_COOKIE_SECURE=false` 關掉）。
- 有效期限：閒置 12 小時過期，最長 7 天一定要重新登入（第 9 節請你決定）。過期的紀錄在每次登入時順便清掉。
- 登出：刪掉伺服器上的紀錄並清 cookie，舊 token 立刻失效。
- 寫入的 API 只有登入、登出，都只收 JSON（`Content-Type: application/json`），加上 SameSite=Strict，可以擋掉跨站偽造請求（CSRF）。

### 3.3 登入失敗次數限制

- 同一個 IP 15 分鐘內失敗 5 次 → 這個 IP 鎖 15 分鐘，回 `429` 和 `Retry-After`。
- 全部 IP 加起來 1 小時失敗 50 次 → 所有登入都延遲回應（每次多等 2 秒），不完全鎖帳號，避免別人故意打錯讓 client 進不去。
- 失敗次數記在 `data/auth.db` 的 `login_attempts` 表（API 重開不會歸零）。
- 每次登入成功、失敗、被鎖、登出都寫一筆紀錄到 `data/auth.db` 的 `auth_events` 表（時間、結果、IP、原因；不記密碼）。也嘗試寫一筆到 mir.db 的動態紀錄（步驟 `auth`）；mir.db 忙碌寫不進去時保留在 auth_events，並在 API 日誌印出警告，不靜默略過。
- 部署到 Agent37 時如果前面有代理伺服器，IP 要從代理的標頭取得；只信任設定好的代理位址，避免別人偽造 IP 繞過限制（部署步驟再確認）。

---

## 4. 資安：絕對不能被讀到的路徑

| 不能被讀到 | 怎麼做到 |
|---|---|
| `.env`（API key、密碼雜湊） | API 不掛任何「把資料夾當網站」的靜態檔服務（StaticFiles），只有明確寫出來的 `/api/...` 路由 |
| `mir.db`、`data/auth.db`、`data/backups/` | 同上；資料庫只在程式內部開啟 |
| 上傳檔（`uploads/`，之後的上傳功能） | 同上；這一步不做上傳 |
| `output/`（含報告內容的檢查檔） | 同上 |
| `data/*.xlsx`、`docs/requirements/`、`docs/competition/`、Confidential 資料夾 | 同上 |
| 報告全文 `extracted_text` | 不放進任何回傳欄位 |
| API 說明頁 `/docs`、`/openapi.json` | 要登入才能看（見第 9 節） |

其他：

- 開發時只聽 `127.0.0.1`（本機），區網其他電腦連不到。部署到 Agent37 時的對外設定另外在部署步驟處理。
- 錯誤回應不帶 Python 錯誤堆疊、檔案路徑或 SQL。
- 前端（s17）之後只會從 `web/dist/`（建置好的前端檔）提供，那時另外加測試；這一步沒有前端。
- 開發時前端用 Vite 的轉發（proxy）連 API，同一個網址來源，不需要開 CORS（跨網域存取）。API 不開 CORS。

用什麼測試證明（都在 `tests/test_api.py`，不連網、不花錢）：

1. **路由清單測試**：列出 app 所有路由，只允許 `/api/` 開頭和登入保護的 `/docs`、`/openapi.json`。以後有人加了靜態檔服務，這個測試會失敗。
2. **路徑嘗試測試**：在測試用的暫存資料夾放內含特殊字串的假 `.env`、假 `mir.db`、假 `output/x.md`、假 `uploads/x.pdf`，登入後請求：`/.env`、`/mir.db`、`/data/auth.db`、`/output/x.md`、`/uploads/x.pdf`、`/api/../.env`、`/%2e%2e/.env`、`/api/reports/..%2f..%2f.env`、`/static/../.env`。全部要回 `404`（或 `422`），而且回應內容不含那個特殊字串。
3. **回傳欄位測試**：報告詳細的回傳不含 `extracted_text`，也不含假全文裡的特殊字串。
4. **錯誤回應測試**：故意讓資料庫查詢出錯，回應是 `500` 加固定訊息，內容不含檔案路徑或 SQL；錯誤有寫進紀錄。
5. **說明頁測試**：沒登入開 `/docs`、`/openapi.json` 回 `401`。

---

## 5. 只做讀取；資料庫結構要不要改

- 除了 `POST /api/auth/login`、`POST /api/auth/logout`，不提供任何 POST、PUT、PATCH、DELETE。有一個測試檢查這件事（列出所有路由的方法）。
- **mir.db 不改結構**：
  - 報告清單的篩選欄位裡，`keyword_id`、`source_domain`、`relevance_level`、`status` 已經有索引；`primary_reader`、`category` 沒有，但目前約 1,000 篇，不需要加。報告到 1 萬篇以上再評估。
  - 動態紀錄依 `id` 查詢，走主鍵。
- **新增一個檔案 `data/auth.db`**（不是改 mir.db），三個表：
  - `sessions`：token 雜湊、建立時間、最後使用時間、過期時間。
  - `login_attempts`：IP、時間、成功與否。
  - `auth_events`：時間、事件（login_ok／login_fail／locked／logout）、IP、原因。
  - 原因：登入狀態要能撤銷（登出立刻失效），而且不能被 pipeline 的長寫入交易擋住（第 2.2 節）。`*.db` 已經在 .gitignore，不會進 Git。

---

## 6. 要新增的套件

| 套件 | 用途 | 版本 |
|---|---|---|
| `fastapi` | 後端 API（含 Starlette 與測試工具 TestClient） | 安裝時用最新穩定版，寫進 `requirements.txt` 鎖定。安裝後跑全部測試，確認支援 Python 3.14 |
| `uvicorn` | 執行 API 的伺服器 | 同上。不裝 `uvicorn[standard]`（Windows 用不到 uvloop） |

不需要新增的：

- 密碼雜湊用內建 `hashlib.scrypt`，不裝 `argon2-cffi`、`bcrypt`、`passlib`。
- 登入 token 用內建 `secrets`、`hmac`，不裝 `itsdangerous`、JWT 套件。
- 登入用 JSON，不裝 `python-multipart`。
- SSE 用 FastAPI 的 `StreamingResponse` 自己輸出，不裝 `sse-starlette`。
- 測試用的 `httpx` 已經安裝（0.28.1）。

`requirements.txt` 新增一段「Stage 2」。目前 requirements.txt 都沒有鎖版本；舊套件要不要一起鎖，見第 9 節。

---

## 7. 測試清單（`tests/test_api.py`）

全部用 `tmp_path` 的假資料庫、假 auth.db、測試裡設定的假帳號（密碼雜湊在測試裡產生），不讀真的 `.env`、`mir.db`、`data/`。

登入：

1. 沒登入請求 `/api/reports`、`/api/reports/1`、`/api/activity`、`/api/activity/stream`、`/api/auth/me`、`/docs` → 全部 `401`。
2. 正確帳密登入 → `204`，cookie 有 `HttpOnly`、`SameSite=Strict`；之後 `/api/auth/me` 回帳號。
3. 密碼錯、帳號錯、兩者都錯 → `401`，三種訊息完全一樣。
4. 同一個 IP 失敗 5 次 → 第 6 次即使密碼正確也回 `429`，有 `Retry-After`；15 分鐘後（測試用假時鐘）可以再登入。
5. 登出後用舊 cookie 請求 → `401`。
6. 閒置超過期限、超過最長期限（假時鐘）→ `401`。
7. 偽造的 cookie、空 cookie → `401`。
8. `.env` 沒設帳號、雜湊或 pepper，或雜湊格式錯 → API 拒絕啟動，錯誤訊息說明缺哪個。
9. `hash-password` 產生的雜湊可以登入；指令輸出不含密碼本身。
10. 登入成功、失敗、被鎖、登出都寫進 `auth_events`；紀錄裡沒有密碼。

報告：

11. **篩選結果正確**：準備約 10 篇不同主題、來源、相關度、主要讀者、類別、日期的假報告，逐一測試每個參數與組合（例如 `relevance=高&relevance=中&category=Competitors`），回傳的 id 清單完全符合預期。
12. `topic` 同時比對 `keyword_id` 和 `topic_ids`；`source` 包含子網域。
13. 日期篩選包含頭尾當天；`date_field=found` 用找到的時間。
14. 預設隱藏 excluded、近似重複、內容不足；`include_hidden=true` 全部出現。
15. 分頁：`total` 正確、第 2 頁接續第 1 頁不重複、`page_size=101` 回 `422`。
16. 錯誤參數（相關度不是四種之一、日期格式錯）→ `422`。
17. 報告詳細：欄位齊全；僅依搜尋摘要的報告 `snippet_only=true` 且摘要有「【僅依搜尋摘要】」；`key_numbers` 有原句；`readers` 有分數與理由；不存在的 id 回 `404`。
18. `/api/reports/filters` 回正確選項；關鍵字 Excel 讀不到時有 `warning`。

動態紀錄：

19. 清單依 id 新到舊，可依 `run_id`、`step`、`status` 篩選，`before_id` 分頁正確。
20. 回傳前再遮蔽一次 key：資料庫裡如果有像 `sk-ant-xxx` 的字串（模擬舊資料），回傳是 `***`。
21. **SSE**：開啟串流後，用 `log_activity()` 寫一筆新紀錄 → 2 秒內從串流收到這筆，`id` 等於新紀錄的 id，內容欄位正確。
22. SSE 帶 `Last-Event-ID` 重連 → 只收到那個 id 之後的紀錄，不重複。
23. SSE 一次寫入 250 筆 → 全部依序收到（分兩批）。
24. SSE 沒登入 → `401`；第 6 條連線 → `429`。
25. SSE 閒置時有 keepalive 註解行（測試把間隔設成 0.2 秒）。

資安（第 4 節）：

26. 路由清單只有 `/api/` 和登入保護的說明頁。
27. 寫入方法只有登入、登出兩個。
28. `.env`、資料庫、上傳檔、`output/` 各種路徑嘗試都讀不到（回應不含特殊字串）。
29. 報告詳細不含全文。
30. 錯誤回應不含路徑或 SQL。

SSE 的輪詢間隔、keepalive 間隔、測試用的最長串流時間都透過設定注入，測試時改短，避免測試卡住。

---

## 8. 分成小步驟

| 步驟 | 內容 | 完成標準 |
|---|---|---|
| A1 骨架 | 安裝 fastapi、uvicorn 並鎖版本；`src/mir/api/`（app、設定、資料庫連線）；`GET /api/health`；`python -m mir api` 在 `127.0.0.1:8000` 啟動；路由清單測試 | 舊測試（390）全部通過；瀏覽器開 `http://127.0.0.1:8000/api/health` 看到 `{"ok": true}`；路由清單測試通過 |
| A2 登入 | `.env` 欄位、`hash-password` 指令、`data/auth.db`、登入、登出、me、失敗限制、所有 `/api/*` 預設要登入、`/docs` 要登入 | 測試 1–10、26、27 通過；使用者在瀏覽器開 `/docs`：沒登入被擋，登入後看得到 |
| A3 報告 | 報告清單、篩選、分頁、詳細、filters | 測試 11–18、29 通過；用真的 mir.db 開 `/api/reports?relevance=高` 看到資料（只讀，不改資料庫） |
| A4 動態紀錄 | 清單、runs、SSE、開發用指令 `fake-activity` | 測試 19–25 通過；手動驗證：開 SSE（`curl -N` 或瀏覽器 EventSource），另一個視窗執行 `python -m mir.api fake-activity`（寫入測試資料庫，不寫 mir.db），10 筆一筆一筆跳出來 |
| A5 資安收尾 | 路徑嘗試、錯誤回應測試；README 與 CLAUDE.md 加啟動方式；STATUS、DECISIONS 更新 | 第 7 節 30 項全部通過、舊測試全部通過；commit 前檢查沒有 `.env`、`*.db`、`output/`、`uploads/` 和 key；使用者確認後 commit + push |

使用者 2026-11-25 決定：A1–A5 一次做完，每步各自一個 commit，最後一起回報。全程不呼叫 Claude、Tavily。

---

## 9. 使用者的決定（2026-11-25 確認）

1. **登入有效期限**：閒置 12 小時過期，最長 7 天。
2. **失敗限制**：同一 IP 15 分鐘內失敗 5 次鎖 15 分鐘；全部 IP 一小時 50 次後只延遲（每次多 2 秒）、不鎖。
3. **`/docs`、`/openapi.json`**：要登入才能看。`.env` 開關 `DOCS_ENABLED`（預設 `true`），設成 `false` 就完全關閉（兩個路徑都回 `404`）。
4. **登入資料放 `data/auth.db`**：同意。`*.db` 在 .gitignore（用 `git check-ignore data/auth.db` 確認），API 沒有任何路徑讀得到它。
5. **報告清單預設隱藏**「排除」、近似重複、內容不足：同意。用同一個查詢參數 `include_hidden` 切換；「最近的報告」和之後的「挑選與歸類」頁都用這個參數。
6. **全文不經 API**：同意。但報告詳細要回傳**每個數字對應的原文句子**（s28 證據對照用）：新增欄位 `number_evidence`，列出摘要、重點、讀者理由裡所有資料型數字，每個數字附原文句子（AI 有引用就用引用句在全文中找到的原句；AI 沒列出的由程式從全文找含這個數字的第一句；找不到時 `found=false`）。只回傳句子，不回傳全文。沿用階段 1 `review.py` 人工抽查清單的同一套函式，不改階段 1 程式。
7. **密碼雜湊**：內建 `hashlib.scrypt`。
8. **鎖定版本**：`requirements.txt` 所有套件（含間接依賴）寫死版本；用全新虛擬環境安裝一次並跑完全部測試。
9. **帳號密碼**：使用者用 `python -m mir.api hash-password` 產生，自己貼進 `.env`。`.env.example` 只放欄位名稱和說明，不放真值。

## 10. 使用者補充（2026-11-25）

A. **本機開發不用 CORS**：s17 的 Vite 設定把 `/api` 轉發到後端（`server.proxy: {"/api": "http://127.0.0.1:8000"}`），前後端看起來是同一個網址。後端不加 CORS middleware，也絕不用萬用字元 `*`。測試：帶 `Origin` 標頭的請求，回應沒有 `Access-Control-Allow-Origin`。

B. **Cookie 的 Secure**：`.env` 的 `COOKIE_SECURE`。本機 `false`、部署 `true`。程式預設 `true`（忘了設時偏安全）；部署步驟要提醒設成 `true`。

> 2026-11-29 更新：這裡寫的 X-Forwarded-For／X-Forwarded-Host 做法已被取代。現在只讀可信代理的 `X-Real-IP`，`X-Forwarded-For`、`X-Forwarded-Host` 一律不讀（見 `docs/memory/DECISIONS.md` 2026-11-29）。

C. **真實 IP**：`.env` 的 `TRUSTED_PROXIES`（逗號分隔的 IP 或網段，例如 `127.0.0.1,10.0.0.0/8`）。只有連線來源 IP 在這個清單裡時，才從 `X-Forwarded-For` 由右往左找第一個不在清單裡的 IP 當真實 IP；沒設定或來源不在清單裡，一律用連線 IP。測試：沒設定信任 proxy 時，每次換一個偽造的 `X-Forwarded-For` 還是會被鎖。

D. **時間格式**：API 回傳的時間一律 ISO 8601 並帶時區（UTC，結尾 `Z`，例如 `2026-11-25T11:02:03Z`）。只有日期、沒有時間的欄位（`published_at`）回 `YYYY-MM-DD`。`date_field=found` 的日期篩選以 UTC 日界計算。

### 測試資料

- 開發和手動測試用複製的資料庫：把 `data/backups/mir-stage1-accepted-20261125.db` 複製到暫存位置，用環境變數 `MIR_DB_PATH` 指定給 API。不寫入正式的 `mir.db`。
- API 啟動時檢查 `MIR_DB_PATH`：檔案不存在、缺 `reports` 或 `activity_log` 表、缺欄位 → 拒絕啟動（不自動建立、不改結構）。指向 `data/backups/` 裡的快照 → 拒絕（避免改到驗收快照）。
- 開發用指令 `python -m mir.api fake-activity`：往 `MIR_DB_PATH` 的資料庫每秒寫一筆假動態紀錄（步驟 `dev_fake`），共 10 筆，用來手動確認 SSE。不呼叫 AI。沒設 `MIR_DB_PATH`、或指向正式 `mir.db`（或 `DATABASE_URL` 指定的資料庫）、或指向 `data/backups/` 時拒絕執行。

### `.env` 欄位（最後版本）

| 欄位 | 說明 |
|---|---|
| `MIR_ADMIN_USERNAME` | 登入帳號 |
| `MIR_ADMIN_PASSWORD_HASH` | `hash-password` 產生的 scrypt 雜湊 |
| `MIR_SESSION_PEPPER` | 隨機字串（至少 32 字元），`hash-password` 會順便印一組 |
| `COOKIE_SECURE` | 本機 `false`，部署 `true`（預設 `true`） |
| `DOCS_ENABLED` | `/docs` 開關（預設 `true`） |
| `TRUSTED_PROXIES` | 信任的 proxy 位址（預設空白 = 不信任任何 proxy） |
| `MIR_DB_PATH` | API 讀的資料庫（不設就用 `DATABASE_URL` 或專案的 `mir.db`） |
| `MIR_AUTH_DB_PATH` | 登入資料庫（預設 `data/auth.db`） |

### 測試數量

第 7 節 30 項，加上 C 的偽造標頭測試，共 31 項（實際 pytest 函式數可能較多，因為有些項目拆成多個參數化案例）。

## 11. 完成紀錄（2026-11-25）

A1–A5 完成。第 7 節 30 項與補充 C 對應的測試（都在 `tests/test_api.py`）：

| 項目 | 測試函式 |
|---|---|
| 1 | `test_every_protected_route_needs_login`、`test_unprotected_routes_are_exactly_known` |
| 2 | `test_login_sets_safe_cookie_and_me`、`test_cookie_secure_flag_from_settings`（補充 B） |
| 3 | `test_wrong_login_same_message` |
| 4 | `test_lockout_after_five_failures`、`test_success_resets_failure_count`、`test_global_failures_only_slow_down`、`test_parallel_wrong_logins_cannot_pass_the_limit`、`test_ipv6_address_rotation_still_locked` |
| 5 | `test_logout_kills_old_cookie` |
| 6 | `test_session_idle_timeout`、`test_session_max_age_even_when_active` |
| 7 | `test_forged_or_empty_cookie` |
| 8 | `test_refuses_to_start_without_login_settings`、`test_refuses_bad_settings`、`test_create_app_refuses_without_account` |
| 9 | `test_hash_password_command`、`test_hash_password_lines_read_by_dotenv`、`test_hash_password_command_rejects` |
| 10 | `test_auth_events_recorded_without_password` |
| 11–14 | `test_report_filters`（19 組參數） |
| 15 | `test_report_paging` |
| 16 | `test_report_bad_params` |
| 17 | `test_report_detail`、`test_report_detail_snippet_only_and_404` |
| 18 | `test_report_filter_options`、`test_report_filter_options_without_workbook` |
| 19 | `test_activity_list_filters_and_paging` |
| 20 | `test_activity_masks_keys_again` |
| 21 | `test_stream_pushes_new_rows_quickly`、`test_stream_one_by_one` |
| 22 | `test_stream_resumes_after_last_event_id` |
| 23 | `test_stream_sends_250_rows_in_order` |
| 24 | `test_stream_needs_login_and_limits_connections` |
| 25 | `test_stream_keepalive` |
| 26 | `test_routes_only_api_and_docs`、`test_no_cors_headers`（補充 A） |
| 27 | `test_only_login_and_logout_write` |
| 28 | `test_files_are_never_served`（22 個路徑） |
| 29 | `test_report_detail`、`test_full_text_never_in_any_report_response` |
| 30 | `test_internal_error_hides_details` |
| C | `test_forged_forwarded_for_ignored_without_trusted_proxy`、`test_forwarded_for_used_only_from_trusted_proxy` |
| 第 4 節第 5 點 | `test_docs_need_login`、`test_docs_can_be_switched_off` |
