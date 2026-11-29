# s21「挑選與歸類」後端寫入 API 計畫

最後更新：2026-11-28。狀態：**使用者已同意**（第 12 節全部照建議，另加一項要求），開始實作 S1–S6。

範圍只有後端：採用／不採用、改分類、匯出 zip、給「挑選與歸類」頁用的讀取 API。前端另外做。不呼叫 Claude、Tavily，不新增套件，不花錢。

依據：進度頁（`PROMPTS_ClaudeCode.html`）s21、s22；路線圖 v2 第 7 節；硬性規則 2、3、8。客戶需求文件不在這個工作目錄（不進 Git），本計畫沒有讀它。

名詞：

- **寫入 API**：會改資料庫的網址。階段 2 前兩步只有「讀取」。
- **自動值／人工值**：自動值是程式分類的結果；人工值是 client 自己改的。
- **生效值**：畫面和匯出實際使用的值。有人工值就用人工值，沒有就用自動值。
- **CSRF**（跨站偽造請求）：別的網頁偷偷讓你已登入的瀏覽器送出操作。
- **migrate**（資料庫升級）：幫舊資料庫加上新的資料表或欄位。

---

## 1. 可以改哪些欄位

`reports` 表目前有三個分類欄位：

| 欄位 | 意思 | 可能的值 | 這次能不能改 |
|---|---|---|---|
| `library` | SharePoint 文件庫（第一層資料夾） | `Public source`、`Internal Insight` | 能 |
| `category` | SharePoint 子資料夾（第二層）。使用者說的「類別」和「子資料夾」，本計畫判斷都是指這四個值 | `Market Trend`、`Competitors`、`Technology`、`Exhibition` | 能 |
| `subcategory` | 更細的子題，例如 `IT/OT Convergence` 或競爭者名稱。不是資料夾 | 自由文字 | 不能（見第 12 節問題 1） |

另外可改「決定」：`adopted`（採用）、`rejected`（不採用）、`undecided`（未決定，預設）。

決定**不寫進** `reports.status`。原因：`newsletter_eligible()`、品質檢查、摘要流程都靠 `status` 判斷（例如 `status = "summarized"`）。`db.py` 的 `REPORT_STATUSES` 裡雖然有 `selected`、`rejected`，但寫進去會讓這些功能壞掉，所以維持不使用。

允許的值寫在 `settings.py`：沿用 `SHAREPOINT_SUBFOLDERS`，新增 `LIBRARIES = ("Public source", "Internal Insight")`。子資料夾對照表照舊用 `config/summarize.toml`，這次不改。

---

## 2. 資料庫改動

### 2.1 新增兩張表，不改 `reports`

選「新表」而不是在 `reports` 加欄位。原因：自動流程只寫 `reports`，完全不碰新表，所以人工值不會被 pipeline 蓋掉，自動值也一直保留，隨時可以改回來。

`report_curation`（每篇最多一列；沒有列等於「未決定、沒有人工值」）：

| 欄位 | 型別 | 說明 |
|---|---|---|
| `report_id` | Integer，主鍵，指向 `reports.id` | 哪一篇 |
| `decision` | String(16)，可空 | `adopted`、`rejected`；空 = 未決定 |
| `user_library` | String(64)，可空 | 人工文件庫；空 = 用自動值 |
| `user_category` | String(64)，可空 | 人工子資料夾；空 = 用自動值 |
| `decided_by` | String(200)，可空 | 最後改「決定」的人 |
| `decided_at` | DateTime，可空 | 最後改「決定」的時間（UTC） |
| `updated_at` | DateTime，可空 | 這一列最後修改時間（UTC） |

`curation_history`（稽核紀錄，只新增、不修改、不刪除）：

| 欄位 | 說明 |
|---|---|
| `id` | 主鍵 |
| `report_id` | 哪一篇（有索引） |
| `field` | `decision`、`library`、`category` |
| `old_value`、`new_value` | 改之前、改之後的**人工值**。空 = 未決定或使用自動值 |
| `changed_by` | 登入帳號 |
| `changed_at` | UTC 時間 |

`report_curation` 的修改和 `curation_history` 的新增在**同一個交易**（一起成功或一起失敗）。

之後 s22 電子報要用的函式放在新模組 `src/mir/curation.py`：`adopted_report_ids(session)`。s22 還要再用 `quality.newsletter_eligible()` 過濾。

### 2.2 舊資料庫怎麼升級

現況：API 啟動時 `check_schema()` 發現缺表或缺欄位就拒絕啟動，而且 API 伺服器從不改結構。**這兩點保持不變**。

做法：

1. `REQUIRED_TABLES` 加入兩張新表。舊資料庫啟動 API 會被拒絕，訊息改成「請先執行 `python -m mir.api migrate`」。
2. 新增指令 `python -m mir.api migrate`。這是建議的升級入口，由人手動執行：
   - 目標資料庫和 API 用同一套規則：`MIR_DB_PATH`，否則 `DATABASE_URL`，否則專案的 `mir.db`。不需要登入設定。
   - 拒絕：檔案不存在、沒有 `reports` 或 `activity_log` 表（不是 mir 的資料庫）、位於 `data/backups/`。
   - 已經是最新：印「不需要升級」，不備份、不改任何東西。
   - 需要升級：先用 SQLite 內建的備份功能，在同一個資料夾存一份 `<原檔名>.before-migrate-<時間>.db`（`*.db` 不進 Git）。備份失敗就停止，不升級。
   - 然後建立缺的表、補可空欄位（不刪不改舊資料），寫一筆動態紀錄 `db_migrate`。整個升級放在同一個 transaction（一組要嘛全部成功、要嘛全部取消的資料庫操作）。直接呼叫 `db.init_db()` 做不到，因為 sqlite3 會讓每個建表指令各自生效（2026-11-28 審查修正）。升級失敗時印出原因和備份檔位置，並試著寫一筆帶錯誤的 `db_migrate` 紀錄；寫不進去也會說。
   - 資料庫忙碌或任何錯誤：印出原因，結束碼 2。
3. 補充：`python -m mir quality`、`run` 等指令本來就會呼叫 `init_db()`，執行它們也會建出新表。文件仍以 `migrate` 為正式做法，因為它會先備份。

合併後的影響（需要主管處理）：使用者現有的開發用資料庫複本要先跑一次 `migrate`。桌面 `MIR後端工具` 的 `.bat`、`.ps1`、`使用步驟.md` 可能要一起更新（不在 Git，也不在我的工作範圍，我沒有看過內容）。

---

## 3. 共同規則

### 3.1 登入

所有新路由都用 `app.add_api_route` 直接掛在 app 上，並加 `Depends(require_session)`。沒登入一律 `401 {"detail": "請先登入"}`。登入檢查排在 CSRF 檢查之前。

### 3.2 CSRF 防護

目前做法：只收 JSON，加上 cookie 的 `SameSite=Strict`。寫入 API 再加兩道檢查。原因：`SameSite` 把同一個主網域下的不同子網域當成「同站」。部署到 Agent37 後，如果別人的沙盒和我們共用主網域，只靠 `SameSite` 擋不住（是否共用要到部署時才能確認）。

兩個寫入路由依序檢查：

| 順序 | 檢查 | 不通過 |
|---|---|---|
| 1 | 已登入 | `401` |
| 2 | 標頭 `X-MIR-Request` 的值是 `1`。別的來源的網頁要帶自訂標頭，瀏覽器會先詢問伺服器；本 API 不開 CORS，所以會被瀏覽器擋下 | `403 {"detail": "缺少安全標頭，請從儀表板操作"}` |
| 3 | 有 `Origin` 標頭：它的「主機:連接埠」要等於請求的 `Host` 標頭，或完整值列在 `.env` 的 `MIR_ALLOWED_ORIGINS`。`Origin: null` 一律拒絕。沒有 `Origin` 但有 `Referer`：用同樣規則檢查 `Referer`。兩個都沒有：放行（第 2 項已經擋住瀏覽器的跨站請求） | `403 {"detail": "請求來源不符，已拒絕"}` |
| 4 | `Content-Type: application/json`（沿用 `require_json`） | `415` |

- 只比對主機和連接埠，不比對 http／https，因為部署時代理伺服器可能在前面處理 https。
- `MIR_ALLOWED_ORIGINS` 是新的可選 `.env` 欄位（逗號分隔，例如 `https://mir.example.com`），預設空白。只有代理伺服器改寫 `Host`、又沒有送可信任的 `X-Forwarded-Host` 時才需要。不接受 `*`；格式錯就拒絕啟動。`.env.example` 加說明。（2026-11-28 由 `ALLOWED_ORIGINS` 改名；還沒部署，不留舊名。）
- 每次 `403` 都在伺服器日誌印一行警告（含路徑和收到的 Origin，不含 cookie）。
- 本機開發用 Vite 轉發（`changeOrigin: false`），`Host` 和 `Origin` 都是 `127.0.0.1:5173`，不用設定。
- 登入、登出：s21 當時沒有改。2026-11-28 使用者決定也檢查 `Origin`：有 `Origin` 標頭就用第 3 項同一個比對函式，不通過回 `403`，而且在驗證密碼之前，不算登入失敗次數。沒有 `Origin` 就照舊處理。不要求 `X-MIR-Request`，不看 `Referer`。
> 2026-11-29 更新：這裡寫的 X-Forwarded-For／X-Forwarded-Host 做法已被取代。現在只讀可信代理的 `X-Real-IP`，`X-Forwarded-For`、`X-Forwarded-Host` 一律不讀（見 `docs/memory/DECISIONS.md` 2026-11-29）。

- 比對用的主機：平常是 `Host`。連線來源在 `TRUSTED_PROXIES` 清單裡，而且有 `X-Forwarded-Host`（代理記下的原始主機名稱）時，改用它；有多個值時取最右邊那個（我們的代理寫的）。寫入路由和登入、登出共用這個規則。

**之後前端送寫入請求時必須：**

```text
方法        PUT
標頭        Content-Type: application/json
            X-MIR-Request: 1
cookie      credentials: "same-origin"（同源，瀏覽器自動帶）
網址        相對路徑 /api/...（不跨網域）
```

`web/src/lib/api.ts` 目前的 `method` 只允許 `GET`、`POST`，前端任務要加 `PUT` 和這個標頭。

### 3.3 資料庫忙碌

品質檢查會佔住 `mir.db` 的寫入鎖 2–3 分鐘（SQLite 同一時間只能一個寫入者）。

- 寫入用另一個專用的資料庫連線物件（engine），`busy_timeout`（等鎖的時間）= 5 秒，設定值 `ApiSettings.write_busy_seconds`，測試改短。
- 這個寫入連線在交易一開始就取得寫入鎖（`BEGIN IMMEDIATE`）。原因：先讀後寫的一般交易，在 WAL 模式下可能不等待就直接失敗；先拿鎖也能保證稽核紀錄的「舊值」正確。
- 5 秒後還拿不到鎖：回 `503`，標頭 `Retry-After: 60`，訊息「系統忙碌（資料正在更新，可能正在跑品質檢查），這次沒有儲存，請稍後再試」。整個交易取消，不會只存一半。
- 紀錄：一定印到伺服器日誌；也嘗試寫一筆 `api_error` 動態紀錄（只等 1 秒）。鎖還在時這筆可能寫不進去，日誌會註明。
- API 不自動重試，也不把寫入排隊。直接告訴使用者沒有存。目前前端 `api.ts` 遇到 `503` 固定顯示「系統忙碌，請稍後再試」。
- **讀取和匯出在這段時間照常可用**。

### 3.4 動態紀錄

用 `db.log_activity()`。`reason` 和 `error` 會自動遮蔽像 key 的字串。

| step | 何時 | 內容 |
|---|---|---|
| `curate_decision` | 決定有改變 | `keyword_id`、`source`（來源網域）、`result_count=1`、`reason="report_id=12 \| decision: undecided -> adopted \| by client"` |
| `curate_classify` | 分類人工值有改變 | 同上，`reason` 列出改了哪些欄位的舊值、新值和生效值 |
| `export` | 每次匯出成功 | `result_count` = 採用篇數，`reason` 列出含注意事項的篇數、檔案大小、帳號 |
| `export`（帶 `error`） | 匯出失敗或超過上限 | 失敗原因 |
| `db_migrate` | 升級指令 | 建了哪些表和欄位、備份檔名 |

- 送出和目前完全相同的值：回 `200`，不寫歷史、不寫動態紀錄、不更新時間（沒有任何寫入）。
- 資料已存好、但之後動態紀錄寫入失敗：回 `200`（資料確實存了，回錯誤會誤導），回應的 `warnings` 放「已儲存，但動態紀錄寫入失敗」，伺服器日誌印出原因。`curation_history` 已經在同一交易寫好，稽核不會漏。
- 前端的 `web/src/lib/steps.ts` 之後要加這幾個步驟的中文名稱；沒加時畫面顯示英文步驟名。

### 3.5 SQL 安全

只用 SQLAlchemy 的物件查詢，所有使用者輸入都當參數傳入，不用字串拼 SQL。唯一新增的固定 SQL 文字是沒有任何輸入的 `BEGIN IMMEDIATE`。

---

## 4. API

| 方法 | 路徑 | 用途 | 寫入 |
|---|---|---|---|
| PUT | `/api/reports/{report_id}/decision` | 採用、不採用、改回未決定 | 是 |
| PUT | `/api/reports/{report_id}/classification` | 改文件庫、子資料夾、改回自動值 | 是 |
| GET | `/api/reports/{report_id}/curation` | 一篇的目前狀態和修改歷史 | 否 |
| GET | `/api/curation/reports` | 「挑選與歸類」頁的清單 | 否 |
| GET | `/api/curation/export` | 下載 zip | 只寫動態紀錄 |

新路由的 `report_id` 限制在 1 到 2^63-1，超出回 `422`。

### 4.1 狀態物件（`curation`）

兩個 PUT 和兩個讀取路由都用同一個格式：

```json
{
  "report_id": 12,
  "decision": "adopted",
  "decided_by": "client",
  "decided_at": "2026-11-28T03:00:00Z",
  "library": {"value": "Public source", "auto": "Public source", "user": null},
  "category": {"value": "Competitors", "auto": "Market Trend", "user": "Competitors"},
  "subcategory_auto": "IT/OT Convergence",
  "internal_only": false,
  "updated_at": "2026-11-28T03:00:00Z"
}
```

`value` 是生效值。`auto` 和 `value` 都可能是 `null`（例如還沒摘要、沒有分類）。沒決定過的報告 `decision` 是 `"undecided"`。

兩個 PUT 的成功回應：`200`，`{"curation": {...}, "changed": true, "warnings": []}`。

### 4.2 決定

```text
PUT /api/reports/12/decision
{"decision": "adopted"}        可用值：adopted、rejected、undecided
```

- `undecided` 就是改回未決定。
- `status = "excluded"`（被規則排除，例如社群網站）的報告不能採用：`409 {"detail": "這篇已被系統排除，不能採用"}`。改成 `rejected`、`undecided` 可以。
- 近似重複、內容不足、尚未摘要、需人工確認的報告可以採用（第 12 節問題 2–4）。

### 4.3 分類

```text
PUT /api/reports/12/classification
{"category": "Competitors"}                     只改子資料夾
{"library": "Internal Insight"}                 只改文件庫
{"library": null, "category": null}             兩個都改回自動值
```

- 欄位有三種狀態：**給字串**＝設人工值；**給 `null`**＝改回自動值；**不給**＝不動。
- 至少要給一個欄位。多餘欄位（包含 `subcategory`）回 `422`。
- 人工值即使和目前自動值相同也會存起來，代表「client 確認過」；之後自動分類改變，生效值仍維持 client 的選擇。
- `internal_only = true`（內部文件，之後上傳功能會用到）的報告不能把文件庫改成 `Public source`：`409 {"detail": "這是僅限內部使用的文件，不能移到 Public source"}`。改文件庫不會改變 `internal_only`。`internal_only` 的報告，文件庫生效值一律是 `Internal Insight`（回應、挑選清單篩選、匯出資料夾都一樣），不管自動值或以前的人工值是什麼；資料庫裡存的值不改。所以改回自動值永遠可以（2026-11-28 審查修正）。

### 4.4 單篇狀態與歷史

`GET /api/reports/12/curation`：

```json
{"curation": {...},
 "history": [{"field": "decision", "old_value": null, "new_value": "adopted",
              "changed_by": "client", "changed_at": "2026-11-28T03:00:00Z"}]}
```

歷史由新到舊，最多 100 筆。

### 4.5 狀態碼

| 碼 | 情況 |
|---|---|
| `200` | 成功 |
| `401` | 沒登入或登入過期 |
| `403` | CSRF 檢查沒過 |
| `404` | 找不到報告：`{"detail": "找不到這篇報告"}` |
| `409` | 狀態不允許：採用被排除的報告；內部文件改到 Public source；匯出時沒有任何採用的報告 |
| `413` | 匯出超過上限 |
| `415` | 寫入請求不是 JSON |
| `422` | 值不對、缺欄位、多欄位、空的 body |
| `500` | 其他錯誤，固定訊息，寫入 `api_error` |
| `503` | `mir.db` 或 `auth.db` 忙碌 |

不做「版本衝突檢查」（兩個分頁同時改時回 `409`）：只有一個使用者，後送出的覆蓋先送出的，兩次都留在歷史裡。

---

## 5. 讀取：新增清單端點，舊 API 不改

**決定：新增 `GET /api/curation/reports`，現有的 `/api/reports`、`/api/reports/filters`、`/api/reports/{id}` 回傳內容完全不變。**

原因：

1. 挑選頁需要每篇的讀者分數（進度頁 s21），現有清單沒有。
2. 挑選頁的分類篩選必須用**生效值**。如果改現有清單，`category=` 篩選和回傳欄位的意思都會變，違反「舊行為不變」。
3. 只加欄位不改篩選，會出現「畫面顯示 Competitors，用 Competitors 卻篩不到」的矛盾。

參數：現有清單的全部參數（`topic`、`source`、`relevance`、`primary_reader`、`category`、`date_from`、`date_to`、`date_field`、`summarized`、`include_hidden`、`page`、`page_size`），另外加 `library` 和 `decision`（`adopted`、`rejected`、`undecided`）。這裡的 `category`、`library` 比對生效值。排序相同。下拉選單沿用 `/api/reports/filters`（文件庫只有兩個固定值）。

隱藏規則：`include_hidden=false`（預設）時隱藏排除、近似重複、內容不足；**但已採用的一定顯示**（附標記）。原因：匯出會包含所有已採用的報告，不能有看不到卻會被匯出的項目（例如採用後品質檢查才標成重複）。

回傳：

```text
{"items": [ {現有清單的全部欄位, "readers": [{"reader": "PM", "score": 3, "reason": "..."}],
             "curation": {...}, "warnings": []} ],
 "page": 1, "page_size": 20, "total": 42, "adopted_total": 7}
```

- 每筆裡原有的 `library`、`category` 仍是自動值（和舊清單一致）；生效值看 `curation`。
- `adopted_total` 是全部已採用篇數（不受篩選影響），就是匯出會包含的篇數。
- `readers` 資料格式壞掉時回空清單並在 `warnings` 說明。
- 不回傳 `extracted_text`，查詢時也不讀這個欄位。

實作：把 `list_reports` 組篩選條件的部分抽成共用函式，兩個清單一起用；現有清單的 19 組篩選測試用來確認行為沒變。

「最近的報告」頁仍顯示自動分類（第 12 節問題 6）。

---

## 6. 匯出 zip

`GET /api/curation/export`，不收任何參數，匯出目前**全部已採用**的報告。

### 6.1 哪些報告會進去

只放 `decision = adopted`。已採用的全部放進去，**不靜默丟掉任何一篇**。有下列情況的，在該篇檔案開頭和中繼資料表的「注意事項」欄標明：

- 近似重複（附保留的那篇編號）
- 內容不足
- 已被系統排除（採用之後才被排除）
- 尚未摘要
- 需人工確認（數字檢查沒過，附原因）
- 僅依搜尋摘要
- 僅限內部使用
- 沒有可用的原文連結
- 資料格式錯誤，部分內容無法讀取

### 6.2 資料夾結構

```text
mir-export-20261128-030000Z.zip
├── metadata.csv
├── Public source/
│   ├── Market Trend/
│   │   └── 0001_全球工業乙太網路交換器市場報告.md
│   ├── Competitors/
│   └── Exhibition/
└── Internal Insight/
    └── Technology/
```

（圖裡空的資料夾只是示意；實際只建立有檔案的資料夾。）

- 用生效值決定資料夾。
- 沒有文件庫或沒有子資料夾，或資料庫裡的值不在允許清單內：該層用 `未分類`。
- 資料夾名稱**只能**來自固定清單（兩個文件庫、四個子資料夾、`未分類`），不使用任何網頁或使用者提供的文字。

### 6.3 每篇一個檔案（Markdown）

內容只有：注意事項、標題、中繼資料（發布者、發布日期、來源網域、主題 ID、相關度、主要讀者、讀者分數、文件庫、子資料夾）、摘要、重點、關鍵數據（類型、數值、引用句，句子超過 600 字就截短）、原文連結。截短時用全形轉半形後的文字找數字位置，再對回原句。只有兩種情況才截：引用句裡有完整的數值；或數值裡的每個數字在引用句都剛好出現一次，而且全部（連同單位）放得進 600 字。其他情況（找不到、有兩個以上可能的位置、相距太遠）整句保留不截。裁切只影響顯示，資料庫存的句子不變。匯出和報告詳細頁（`number_evidence` 的原文句子）共用 `export.clip_quote`。差別只有一點：詳細頁的句子是從全文找出來的，可能就是整篇全文，所以一律裁到 600 字加省略號以內（不確定位置時，以第一個像的位置為中心；找不到就取開頭）。任何裁切都不露出半個數字（2026-11-28）：數字連同正負號、括號、前後的貨幣（中英文）、千分位寫法（逗號、空格、撇號）、單位（英文不分大小寫、中文）和範圍（~、-、至、到、to）視為一個整體；切點落在它裡面或緊鄰的詞時，往內移到 40 字內最近的子句界線（後面接空白的英文標點、中文標點、括號、換行），沒有就把整組數字連同相鄰的詞拿掉。切點只會往內移，所以不會超過上限。清單沒列到的單位字，靠「連相鄰的詞一起拿掉」保護，只保護緊鄰的一個詞（中文最多 4 字）。引用句只有在這篇通過數字核對（`summary_check` 是 `ok`）時才標「原文句子」；其他情況（需人工確認、沒檢查過）一律標「AI 引用句（未通過原文核對，使用前請對照原文）」（硬性規則 2，2026-11-28 審查修正）。

- 不放：`extracted_text`、搜尋摘要 `snippet` 欄位、下載的原檔、讀者理由、AI 引用的完整數字清單（硬性規則 3）。匯出查詢不讀 `extracted_text` 欄位。
- 數據照資料庫原樣放，匯出時不產生新數字（硬性規則 2）。
- 每篇附原文連結。只放 `http`、`https` 網址；其他情況寫「無可用的原文連結」並列入注意事項。
- 標題、摘要等來自網頁和 AI 的文字，要把 `<`、`>`、`&`、`[`、`]` 轉成安全寫法，單行欄位移除換行，避免在檢視器裡變成 HTML、假連結或假標題。

### 6.4 中繼資料表 `metadata.csv`

UTF-8 加 BOM（讓 Excel 正確顯示中文），每篇一列，按編號排序。欄位：

`編號, 檔案路徑, 標題, 原文連結, 來源網域, 發布者, 發布日期, 系統找到時間(UTC), 文件庫, 子資料夾, 分類方式, 系統子題, 主題ID, 相關度, 主要讀者, 讀者分數, 摘要依據, 數字檢查, 僅限內部使用, 注意事項, 採用者, 採用時間(UTC)`

- `分類方式`：兩個分類都沒有人工值寫「自動」，否則寫「人工」。例外：人工選的文件庫被 `internal_only` 改成 `Internal Insight` 時寫「強制（僅限內部）」；如果子資料夾是人工改的，寫「強制（僅限內部）；子資料夾人工」。`.md` 不寫分類方式。
- `讀者分數`：例如 `業務:1；研發:2；PM:2；主管:3`。
- 防止 CSV 公式注入（試算表把儲存格當公式執行）：以 `=`、`+`、`-`、`@`、Tab、換行開頭的儲存格（前面有空白也算），前面加單引號 `'`。

### 6.5 安全檔名

格式固定為 `<至少 4 位的報告編號>_<清理過的標題>.md`。每個檔名都帶編號，所以標題相同、只差大小寫（Windows、Mac 預設視為同名）、清理後相同，都不會撞名。

標題清理順序：

1. Unicode 正規化（NFC，同一個字統一成同一種編碼）。
2. 移除所有控制字元與隱藏字元（Unicode C 類：包含 NUL、零寬字元、文字方向反轉字元、不成對代理字元）。換行和 Tab 先換成空格。
3. `< > : " / \ | ? *` 換成空格。中文、日文、全形字元保留。
4. 連續空白併成一個；去掉開頭與結尾的點和空格。
5. 長度上限：同時符合 UTF-8 120 bytes 以內、80 字元以內；從完整字元切，不切壞中文。切完再做一次第 4 步。（macOS 單一檔名上限 255 bytes；Windows 整條路徑預設上限約 260 字元。）
6. 清完是空的就用 `report`。
7. Windows 保留名稱（`CON`、`PRN`、`AUX`、`NUL`、`COM0`–`COM9`、`LPT0`–`LPT9`，含上標數字版本，不分大小寫，看第一個點之前的部分）前面加 `_`。加上編號前就先處理，函式單獨使用也安全。

路徑安全：zip 內路徑只由「固定資料夾名稱 + 清理過的檔名」組成。寫入前再檢查每一段：不是空字串、`.`、`..`，不含 `/`、`\`、NUL。檢查沒過就讓整次匯出失敗並記錄。

### 6.6 大小與回應

- zip 在記憶體中建立，不在磁碟留檔。
- 上限：最多 1,000 篇；壓縮前內容合計最多 50 MB。超過回 `413`，說明目前數量和上限，不產生部分檔案。
- 沒有任何已採用報告：`409 {"detail": "還沒有採用任何報告，沒有東西可以匯出"}`。
- 成功：`200`，`Content-Type: application/zip`，`Content-Disposition: attachment; filename="mir-export-YYYYMMDD-HHMMSSZ.zip"`，`X-MIR-Export-Count: 7`。
- 所有報告資料用一次查詢取得，避免匯出中途資料改變造成前後不一致。

### 6.7 GET 不改狀態

匯出不改任何報告、決定、分類。唯一的寫入是新增一筆 `export` 動態紀錄（稽核用）。因此匯出不需要 CSRF 標頭，但需要登入；別的網站因為沒有 CORS，也讀不到下載內容。

這筆動態紀錄只等 1 秒。寫不進去（例如品質檢查中）時**匯出照常成功**，回應加標頭 `X-MIR-Warning: activity-log-failed`，伺服器日誌印出原因。

前端建議用 `fetch` 下載（不要只放超連結），這樣 `401`、`409`、`413`、`503` 的訊息能顯示在畫面上。

---

## 7. 檔案

| 檔案 | 動作 | 內容 |
|---|---|---|
| `src/mir/db.py` | 修改 | 新增 `ReportCuration`、`CurationHistory` 兩個 model 和決定的常數 |
| `src/mir/settings.py` | 修改 | 新增 `LIBRARIES` |
| `src/mir/curation.py` | 新增 | 生效值、套用修改加歷史、`adopted_report_ids()`。不依賴 FastAPI，s22 可直接用 |
| `src/mir/export.py` | 新增 | 安全檔名、Markdown、CSV、zip。純函式，不依賴 FastAPI |
| `src/mir/api/routes_curate.py` | 新增 | 5 個路由、輸入格式驗證、匯出上限 |
| `src/mir/api/security.py` | 修改 | CSRF 檢查函式 `require_same_origin`（第 3.2 節第 2、3 項） |
| `src/mir/api/config.py` | 修改 | `MIR_ALLOWED_ORIGINS`、`write_busy_seconds`、匯出上限 |
| `src/mir/api/app.py` | 修改 | 寫入 engine、忙碌的 `503` 處理、註冊新路由 |
| `src/mir/api/database.py` | 修改 | `REQUIRED_TABLES`、錯誤訊息、migrate 函式 |
| `src/mir/api/cli.py`、`src/mir/__main__.py` | 修改 | `migrate` 子指令與說明文字 |
| `src/mir/api/routes_reports.py` | 修改 | 只把篩選條件抽成共用函式，行為不變 |
| `.env.example` | 修改 | `MIR_ALLOWED_ORIGINS` 說明（只放欄位名稱和說明） |
| `tests/test_curate_api.py` | 新增 | 第 9 節 |
| `tests/test_api.py` | 修改 | 第 8 節 |

---

## 8. 必須修改的舊測試

| 測試（`tests/test_api.py`） | 改法 | 原因 |
|---|---|---|
| `test_only_login_and_logout_write` | 改名 `test_only_known_routes_write`；`WRITE_ROUTES` 加兩個 PUT。仍然要求寫入路由「剛好」是這 4 個 | s16 的「只讀」範圍在 s21 擴大。以後多出任何寫入路由仍會失敗 |
| `test_unprotected_routes_are_exactly_known` | `expected_protected` 加 5 個新路徑；`PUBLIC_ROUTES` 不變 | 確認新路由都存在而且需要登入 |

預期其他舊測試不用改。`test_every_protected_route_needs_login`、`test_routes_only_api_and_docs` 會自動涵蓋新路由。`test_db_missing_column_refused_and_not_altered` 的舊資料庫仍回「缺欄位」。`tests/e2e_seed.py` 用 `init_db()` 建資料庫，會自動包含新表，不用改。不改 `web/`。

---

## 9. 測試清單（`tests/test_curate_api.py`）

全部用 `tmp_path` 的假資料庫、執行時產生的隨機帳號密碼，不連網。

資料庫與 migrate：

1. `test_api_refuses_db_without_curation_tables`：舊結構的資料庫啟動被拒，訊息含 `migrate`；資料庫結構沒有被改。
2. `test_migrate_creates_tables_with_backup_and_keeps_data`：升級後有兩張新表、舊報告內容不變、備份檔存在且是舊結構、有 `db_migrate` 紀錄。
3. `test_migrate_twice_does_nothing`：第二次不產生新備份。
4. `test_migrate_refuses`（參數化）：不存在、`data/backups/`、非 mir 資料庫。結束碼 2，沒有建立或修改檔案。
5. `test_migrate_stops_when_backup_fails`：備份失敗時沒有升級。

登入與 CSRF（兩個寫入路由各跑一次）：

6. `test_write_needs_login`：沒登入、帶齊標頭，仍是 `401`，資料沒變。
7. `test_write_without_custom_header_rejected`：缺標頭或值不是 `1` 回 `403`，資料沒變。
8. `test_write_wrong_origin_rejected`（參數化）：外部網域、同主網域的另一個子網域、不同連接埠、`null`、只有錯誤的 `Referer`。回 `403`，資料沒變。
9. `test_write_allowed_origins`（參數化）：Origin 等於 Host、列在 `MIR_ALLOWED_ORIGINS`、兩個標頭都沒有。回 `200`。
10. `test_allowed_origins_setting_rejects_bad_values`：`*`、缺 http／https、含路徑時拒絕啟動。
11. `test_write_needs_json`：表單或純文字回 `415`。

決定：

12. `test_decision_adopt_reject_undecided`：三種切換；回應格式正確；`reports` 整列完全沒變。
13. `test_decision_invalid_values`（參數化）：未知值、缺欄位、多欄位、空 body 回 `422`；超大編號回 `422`。
14. `test_unknown_report_404`：兩個 PUT 和歷史路由。
15. `test_adopt_excluded_report_409`：不能採用；改 `rejected` 可以。

分類：

16. `test_classification_override_and_effective_value`：`reports.library`、`category` 保持自動值，生效值是人工值。
17. `test_classification_revert_to_auto`：`null` 改回自動值；不給的欄位不動。
18. `test_classification_invalid_values`（參數化）：錯的子資料夾、錯的文件庫、`subcategory`、`{}`、數字型別。回 `422`，資料沒變。
19. `test_override_survives_pipeline_changes`：直接改自動分類，再執行真的 `reset_summary()`，人工值和決定都還在。
20. `test_internal_only_cannot_move_to_public`：`409`。

稽核、紀錄、忙碌：

21. `test_audit_rows`：每個有改變的欄位一筆歷史，含人、時間、舊值、新值；歷史由新到舊。
22. `test_each_write_logs_activity`：兩種 step 的內容正確。
23. `test_same_value_writes_nothing`：`changed=false`，沒有新的歷史和動態紀錄。
24. `test_log_failure_after_save_is_reported`：資料已存、回 `200` 加 `warnings`、日誌有訊息。
25. `test_busy_database_gives_503`：另一個真的 SQLite 連線持有寫入鎖，兩個 PUT 回 `503` 和 `Retry-After`，資料沒變，伺服器日誌有紀錄；放開鎖後再送成功。
26. `test_write_waits_for_short_lock`：鎖在等待時間內放開，寫入成功。
27. `test_history_and_change_are_atomic`：歷史寫入失敗時，決定也沒有被改。

清單：

28. `test_curation_list_needs_login_and_has_readers_and_state`。
29. `test_curation_list_filters_use_effective_values`：改分類後用 `category`、`library`、`decision` 篩選。
30. `test_curation_list_hides_flagged_but_keeps_adopted`：隱藏規則和 `adopted_total`。
31. `test_curation_list_bad_params_and_paging`。

匯出：

32. `test_export_needs_login`、`test_export_nothing_adopted_409`。
33. `test_export_structure_only_adopted`：zip 的路徑清單完全符合預期；不採用和未決定的不在裡面；中文檔名讀回正確。
34. `test_export_uses_effective_classification`：缺分類的進 `未分類`；資料庫放惡意分類值（`../..`）也進 `未分類`。
35. `test_export_content_and_no_full_text`：有摘要、重點、關鍵數據、原文連結；全文、snippet、讀者理由的特殊字串在 zip 任何檔案都找不到。
36. `test_export_flags`：第 6.1 節每一種情況都有標明。
37. `test_export_metadata_csv`：BOM、欄位名稱、列數、內容、路徑和 zip 實際檔案一一對應。
38. `test_export_csv_formula_injection`。
39. `test_safe_filename`（參數化）：`../`、`..\`、絕對路徑、`C:\x`、NUL、控制字元、文字反轉字元、保留名稱、開頭的點、結尾的點和空格、非法字元、很長的中文和表情符號（檢查 bytes 和字元上限）、空字串、中文保留。
40. `test_export_hostile_titles_stay_inside_zip`：惡意標題做整包匯出；每個路徑都不含 `..`、反斜線、開頭斜線；解壓到暫存資料夾後所有檔案都在資料夾內。
41. `test_export_same_titles_do_not_collide`。
42. `test_export_unsafe_url_and_markup_are_neutralised`：`javascript:` 網址不成為連結；`<script>` 被轉成安全寫法。
43. `test_export_limits_413`：篇數和大小超限（測試把上限設小），有帶 `error` 的 `export` 紀錄。
44. `test_export_logs_activity_and_changes_no_state`：匯出前後 `reports`、兩張新表內容完全相同，只多一筆 `export` 紀錄。
45. `test_export_works_while_database_locked`：有寫入鎖時匯出成功，帶 `X-MIR-Warning`。

舊 API 不變：

46. `test_existing_read_api_unchanged_by_curation`：採用並改分類後，三個舊讀取路由的回傳和修改前完全相同。

---

## 10. 步驟

每步先寫測試、確認失敗、實作、確認通過，各自一個 commit。

| 步驟 | 內容 | 完成標準 |
|---|---|---|
| S1 | 兩個 model、`LIBRARIES`、`check_schema`、`migrate` 指令 | 測試 1–5 和全部舊測試通過 |
| S2 | CSRF 檢查、`MIR_ALLOWED_ORIGINS`、寫入 engine、`503`、`curation.py`、決定路由、歷史、動態紀錄、單篇狀態與歷史路由；改第 8 節舊測試（先加已完成的路由） | 決定路由的測試 6–15、21–27 和全部舊測試通過 |
| S3 | 分類路由 | 測試 16–20 通過；6–11、14、21–23、25 擴到分類路由 |
| S4 | 抽出共用篩選條件、挑選清單 | 測試 28–31、46 通過；舊清單測試全部通過 |
| S5 | `export.py`：安全檔名、Markdown、CSV、zip | 測試 39 和純函式部分通過 |
| S6 | 匯出路由、`.env.example`；第 8 節舊測試補到最後版本 | 測試 32–45 通過；全部 pytest、`npm run build`、`npm test` 通過；不跑 `npm run e2e` |

目前基準：pytest 514 通過、1 跳過（2026-11-28 在這個工作目錄實際執行）。

---

## 11. 要主管更新的文件（我不改）

- `CLAUDE.md`：資料夾結構（`curation.py`、`export.py`、`routes_curate.py`）、指令 `python -m mir.api migrate`、「除登入登出外沒有寫入 API」那句要改、寫入路由慣例（`require_session` + `require_same_origin` + `require_json`，用寫入專用 engine）。
- `README.md`：升級資料庫的步驟、匯出說明。
- `STATUS.md`、`DECISIONS.md`：本計畫確認的決定。
- 桌面 `MIR後端工具`：啟動前要先 `migrate` 開發用資料庫。
- 前端任務：第 3.2 節的標頭、`api.ts` 加 `PUT`、`steps.ts` 加步驟名稱、用 `fetch` 下載匯出檔。
- 部署任務：升級正式資料庫要跑 `migrate`；視代理伺服器決定要不要設 `MIR_ALLOWED_ORIGINS`。

---

## 12. 請使用者決定

**使用者決定 2026-11-28：全部照建議；關鍵數據旁附原文句子。** 匯出的每個 `.md` 裡，每個關鍵數據旁邊直接放它的原文句子（`key_numbers` 的 `quote`，和報告詳細頁顯示的是同一句），超過 600 字照樣截短。

| # | 問題 | 建議 | 其他選項 |
|---|---|---|---|
| 1 | 可以改哪些分類？進度頁寫可改「文件庫」和「子資料夾」；資料庫另外有一欄更細的「子題」 | **只改文件庫（二選一）和子資料夾（四選一：Market Trend、Competitors、Technology、Exhibition）**。子題只顯示、不能改，它不影響資料夾 | 子題也開放自由輸入 |
| 2 | 已採用、但被標「近似重複」或「內容不足」的報告，匯出要不要放？ | **放進去並標明**。是 client 自己選的，不應該偷偷消失。電子報（s22）照進度頁仍排除 | 匯出也排除，另列清單 |
| 3 | 已採用、但「需人工確認」（摘要裡有數字沒通過檢查）的報告？ | **放進去，檔案開頭和中繼資料表清楚警告**，附原因。貼到 SharePoint 前要人工核對（硬性規則 2） | 匯出時排除；或不准採用 |
| 4 | 還沒摘要的報告能不能採用？ | **可以**。匯出檔只有基本資料和原文連結，標「尚未摘要」 | 不准採用 |
| 5 | 匯出的每篇檔案用什麼格式？ | **Markdown（`.md`）**：純文字、不用新套件、Mac 和 Windows 都能開。缺點是沒有排版 | `.html`（瀏覽器開起來較漂亮）；Word（需要新套件） |
| 6 | 改了分類後，「最近的報告」頁要顯示哪個分類？ | **這次先維持自動分類**（舊 API 不動），挑選頁顯示人工分類。做前端時再看要不要加 | 現在就在舊 API 加新欄位（舊欄位不變） |
| 7 | 「僅限內部使用」的文件能不能移到 Public source？ | **不能**，避免內部文件被當公開資料。把公開報告移到 Internal Insight 不會自動變成「僅限內部使用」 | 允許移動 |
| 8 | 舊資料庫怎麼升級？ | **手動執行一次 `python -m mir.api migrate`**，會先自動備份 | API 啟動時自動升級（要放棄「API 不改結構」的原則） |
