# 「已用於電子報」計畫

驗收例子：`docs/features/newsletter_used.feature`（NU-01–NU-20，使用者 2026-12-09 確認）。

## 1. 使用者的決定（2026-12-09）

- 產生過電子報就算用過（2026-12-06 決定）；存成「需人工確認」也算。
- 一期 = 台灣時間的一週，週一 00:00 起算；同一週內重新產生，同一批報告照樣可以放。
- 用在四份裡任一份，之後各週四份都不放。
- 「加回」按鈕只在電子報頁「沒放進去」清單；挑選頁卡片只顯示淡灰標籤。
- 上線時，伺服器上已存的四份電子報放過的報告算已用（NU-20）。

## 2. 資料

新表 `newsletter_use`（`db.py` 加 model `NewsletterUse`），一篇報告一列：

| 欄位 | 型別 | 說明 |
|---|---|---|
| `report_id` | Integer，主鍵，FK reports.id | |
| `used_on` | Date | 最近一次產生的台灣日期（標籤顯示這個，月/日） |
| `week_start` | Date | `used_on` 那週的週一（台灣日期） |
| `used_at` | DateTime（UTC） | 最近一次產生的時間 |
| `returned_at` | DateTime（UTC），可空 | 加回的時間；空 = 沒加回 |
| `returned_by` | String(200)，可空 | 加回的人 |

- 產生並存下電子報時（`newsletter._save`，和存電子報同一個交易）：這份放的每篇報告 upsert 一列，`used_on`、`week_start`、`used_at` 換成這次，`returned_at`、`returned_by` 清空。存失敗（含 Conflict）就沒有任何改變。
- 只修改內容（`save_edit`）不動這張表。
- 「目前用過」= 有一列而且 `returned_at` 是空的。
- 「這期不放」= 目前用過，而且 `week_start` 早於現在的台灣週一。
- 加入 `api/database.py` 的 `REQUIRED_TABLES`；伺服器要先 `python -m mir.api migrate`。
- NU-20：`upgrade_schema` 在同一個交易裡，如果這次才建 `newsletter_use`，就用 `newsletter_drafts` 補資料：每份的 `report_ids` 各寫一列，`used_on` = 該份 `generated_at` 的台灣日期（同一篇在多份裡取最晚的）；`report_ids` 裡已經不存在的報告略過。表已存在就不補。

## 3. 選取規則（`newsletter.plan_newsletters`）

- `plan_newsletters(session, settings, now)` 多一個參數 `now`（UTC，API 用 `_now(app)`），算出現在的台灣週一。
- `_left_out` 原本的理由都檢查完、報告可以放之後，再檢查「這期不放」：理由文字 `已用於 MM/DD 電子報`，代碼 `newsletter.excluded.used`，params `{"date": "YYYY-MM-DD"}`（`used_on`）。所以原本就不能放的報告照舊顯示原本的理由；這篇只列一次（`reader` 是 null）。
- 加回不影響排序；照原本的 `_rank` 和每份上限。

## 4. API

### 4.1 加回：`PUT /api/reports/{report_id}/newsletter-use`

- 依序 `require_session`、`require_same_origin`、`require_json`；用 `ReportId`（超過上限 422，找不到報告 404）；寫入專用 engine。
- body：`{"returned": true}`（只接受 true；其他值或多欄位 422）。
- 這篇目前用過：寫 `returned_at`、`returned_by`，寫一筆動態紀錄（step `newsletter_return`，reason `report=#N | by 使用者`），回 200。
- 這篇沒有用過（沒有列，或已加回）：回 200，不改任何東西，不寫動態紀錄。
- 回應：`{"report_id": N, "newsletter_used": null}`。
- 加進 `tests/test_api.py` 的寫入路由清單測試。

### 4.2 讀取

- `GET /api/newsletter` 的 `excluded` 多一種 `code: "newsletter.excluded.used"`，`params.date` 是 `YYYY-MM-DD`。
- `GET /api/curation/reports` 每個 item 多一個欄位 `newsletter_used`：目前用過是 `{"date": "YYYY-MM-DD"}`，否則 `null`（不管是不是本週）。

## 5. 前端

- `api.ts` 加 `returnToNewsletter(reportId)`（30 秒逾時，照存檔規則）。
- 電子報頁「沒放進去」清單：`code` 是 `newsletter.excluded.used` 的那一列加「加回」按鈕（`BTN`）。按下時按鈕停用；成功後重新讀 `GET /api/newsletter`，並 `useToasts().success("add_back")`；失敗顯示在那一列（`ALERT_DANGER`），`console.error`，不跳通知。這一列會移走，所以不加原地的勾。
- 挑選頁卡片（`CurateCard`）：`newsletter_used` 不是 null 時，上段標籤列加淡灰標籤（`CHIP`，和分類標籤一樣），文字「已用於 MM/DD 電子報」。卡片上沒有按鈕。
- i18n（中、英）：
  - `newsletter.excluded.used`：已用於 {date} 電子報 ／ Used in the {date} newsletter
  - `curate.newsletter_used`：同上
  - `newsletter.add_back`：加回 ／ Add back
  - `toast.add_back`：已加回 1 篇 ／ Added back 1 report；`toast.add_back_n`：已加回 {n} 篇 ／ Added back {n} reports
  - 動態紀錄 step `newsletter_return`：加回電子報 ／ Added back to newsletter
  - `{date}` 顯示成 `MM/DD`（台灣日期，前端用 `Intl.DateTimeFormat` 的 `formatToParts`，不靠輸出格式）。

## 6. 測試對照

QA 寫測試時每個測試名稱帶 NU 編號；另加一個測試檢查 NU-01–NU-20 都有對應的測試。主要流程（NU-06、NU-11、NU-16、NU-18）用 Playwright e2e；其他在 pytest（`tests/test_newsletter_used.py`）與 Vitest。e2e 不能真的呼叫 AI，所以「產生過」的狀態由 `tests/e2e_seed.py` 直接寫進 `newsletter_use`。

## 7. 完成紀錄

- 2026-12-09：例子與計畫 `996aecb`；測試鎖定 `1aa37a5`；程式 `c741b98`（後端）、`a2656c1`（前端）、`881bad0`（審查的 low：補標遇到壞資料略過並寫出注意事項、`init_db` 先建表時也會補標、加回後重新讀取有逾時）；鎖定測試經核准修正 `0adac2d`（NU-16、NU-18 假 AI 回答全部預計的報告；`test_newsletter.py` 固定時鐘；挑選 API 清單加新路由與欄位）。
- 審查：一般審查 PASS（2 個 low 已修）；資安審查 PASS（補標的 low 已修；「本週用過的報告也能用 API 加回」不修：不會遺失或外洩資料，下次產生會重新標記）。
- 測試（一次跑一個）：pytest 2542 過 44 跳過（分 4 批）；Vitest 876；build；e2e 165 過 1 跳過（Chromium、WebKit）。
- 部署：伺服器要先 `python -m mir.api migrate`（新增 `newsletter_use`，同時從已存的四份電子報補標，NU-20）。

情境對照：

| 情境 | 測試 |
|---|---|
| NU-01–NU-05、NU-07–NU-10、NU-12、NU-13、NU-15、NU-17、NU-19、NU-20 | `tests/test_newsletter_used.py`（名稱帶 nuXX） |
| NU-06、NU-11、NU-16、NU-18 | 同上，加 `web/e2e/newsletter-used.spec.ts`（Chromium、WebKit） |
| NU-11、NU-14 | `web/src/pages/NewsletterPage.used.test.tsx` |
| NU-16 | `web/src/components/CurateCard.used.test.tsx` |
| NU-18 | `web/src/lib/i18n/newsletterUsed.test.ts` |
| 每個編號都有測試 | `tests/test_newsletter_used_coverage.py` |
