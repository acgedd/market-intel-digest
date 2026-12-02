# s22 電子報 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 「電子報」頁：從 s21 採用的報告，用 Sonnet 產生業務、研發、PM、主管四份電子報建議；分四個分頁，可修改（存到伺服器）、帶格式複製、下載 HTML／Markdown。

**Architecture:** 程式先決定每份放哪幾篇，依讀者分數排序，每份最多 8 篇。AI 只寫三樣東西：本期重點、每篇「為什麼要看」、精簡摘要。AI 依 report_id 回 JSON。標題、發布單位、日期、連結、標示一律由程式從資料庫填入，所以 AI 加不進沒採用的報告，也改不了連結。數字只准出現該篇 `key_numbers` 裡有的；不通過就重寫一次，仍不通過就存起來並標「需人工確認」。電子報存成 Markdown，前端用自己寫的小轉換器做預覽、HTML 下載和帶格式複製，不用 `dangerouslySetInnerHTML`。

**Tech Stack:** Python 3.14、FastAPI、SQLAlchemy、Pydantic、Anthropic SDK（經 `llm.call_sonnet`）；React 19、TypeScript、Vitest、Playwright。

**Spec:** `docs/planning/ROADMAP_市場情資自動化系統_v2.md` 第 5 節、`docs/planning/PROMPTS_ClaudeCode.html` s22（第 89 行），加上本計畫「使用者的決定」一節。核准後，本檔複製到 `docs/planning/s22_newsletter_plan.md`（專案慣例；不放 `docs/superpowers/`）。

## Context

s21（挑選與歸類）已上線，client 已經能採用報告。路線圖下一步是 s22：把採用的報告變成四類讀者各一份的電子報建議，client 修改後自己複製去寄。系統不寄信。完成標準有三個：四份角度明顯不同；只出現被採用的報告；數字檢查通過。

## 使用者的決定（2026-12-01）

1. 修改存到伺服器（「儲存修改」按鈕），重新整理或換電腦都還在。
2. 已採用但摘要「需人工確認」的報告不放進電子報，列在「未放入」清單並寫原因。
3. 每份最多 8 篇（`config/newsletter.toml` 可改）。超過的依分數排序，列為「未放入：超過上限」。
4. 「複製」複製帶格式內容（text/html，同時附 text/plain）。瀏覽器不支援時改複製純文字，並告訴使用者。

## Global Constraints

- 只用 `curation.adopted_report_ids()` 且 `quality.newsletter_eligible()` 為真且 `summary_check != "needs_review"` 的報告（硬性規則 2、s21 決定 #2）。
- 數字只能用 `key_numbers`（DECISIONS 2026-11-13）。檢查用 `summarize.unsupported_numbers(written, source)`；不通過重寫一次，仍不通過就存起來，`check = "needs_review"`。
- 每篇都附原文連結（硬性規則 2）。`summary_basis == "snippet_only"` 標「僅依搜尋摘要」，`internal_only` 標「僅限內部使用」。這兩個標示由程式加，不由 AI 寫。
- 讀者分數：3 分優先（其中 `primary_reader` 最優先），2 分補充，1 分不放。`listed_readers()` 留下的 score None（舊格式）當 2 分。
- 系統不寄信、不讀收件人名單（硬性規則 4；路線圖 v2 拿掉寄送）。
- 「為什麼要看」不得含 `config/summarize.toml` 的 `banned_reason_phrases`。
- 呼叫 AI 只透過 `llm.call_sonnet`，模型 `claude-sonnet-5-5`。四份 prompt 分開放 `src/mir/prompts/`，檔名帶版本號。
- 花費上限：最近 24 小時電子報 AI 花費合計 US$2.0（`config/newsletter.toml`），和英文版的 US$1 分開算。
- 寫入路由慣例：`require_session` → `require_same_origin` → `require_json`；寫入專用 engine（`BEGIN IMMEDIATE`）；修改和動態紀錄同一交易；同步改 `tests/test_api.py` 的 `WRITE_ROUTES`。
- 錯誤碼沿用英文版：409 另一份產生中或內容已被別處更新、429 超過上限、501 伺服器沒有 key（不用 503）、502 AI 失敗、404 讀者代號錯、422 內容太長。
- 前端：不用 `dangerouslySetInnerHTML`；外部連結過 `safeExternalUrl`；錯誤顯示在畫面（`role="alert"`）並 `console.error`；請求一定有逾時，逾時當 `ApiError(0)`。
- 不新增 npm 套件。markdown 轉換自己寫，只支援本計畫定義的格式。
- worker 一律 Sonnet，最多同時 3 個；pytest、Vitest、e2e 一個跑完才跑下一個；會花錢的實測和連 Agent37 由經理先問使用者。

## Review Focus

1. 重新產生會蓋掉 client 的修改。有修改時要先在頁面上確認（不用 `window.confirm`）。測試在 Task F2。
2. 產生後採用的報告有變動，舊電子報要標「建議重新產生」（`stale`）。測試在 Task B1、B3。
3. client 在編輯框貼了 `<script>`、`javascript:` 連結或 HTML，預覽、複製、下載都只能當文字。測試在 Task F1。
4. 產生到一半失敗或逾時：伺服器的鎖要放掉，下一次產生不能永遠 409；前端要顯示錯誤。測試在 Task B2、F2。
5. 兩個分頁同時存同一份：後存的拿到 409，不能靜默蓋掉。測試在 Task B3。

---

## 檔案

| 檔案 | 責任 |
|---|---|
| `config/newsletter.toml`（新） | prompt 檔名、effort、每份上限、每日花費上限、字數上限 |
| `src/mir/settings.py`（改） | `NewsletterSettings`、`load_newsletter_settings()` |
| `src/mir/db.py`（改） | `NewsletterDraft` 表 `newsletter_drafts` |
| `src/mir/api/database.py`（改） | `REQUIRED_TABLES` 加 `NewsletterDraft` |
| `src/mir/newsletter.py`（新） | 分配、Markdown 組裝、檢查、產生、存修改 |
| `src/mir/prompts/newsletter_{sales,rd,pm,ceo}_v1.md`、`newsletter_v1_input.md`、`newsletter_v1_retry.md`（新） | 四份 system prompt、共用輸入、重寫 |
| `src/mir/api/routes_newsletter.py`（新） | GET 狀態、PUT 產生、PUT 存修改 |
| `src/mir/api/app.py`（改） | 註冊路由 |
| `tests/test_newsletter.py`、`tests/test_newsletter_api.py`（新） | pytest |
| `web/src/lib/timeout.ts`（新，從 `CurationControls.tsx` 搬出） | `withTimeout` 共用 |
| `web/src/lib/newsletterMarkdown.ts`（新） | 解析 Markdown 子集、轉 HTML（全部跳脫） |
| `web/src/lib/clipboard.ts`（新） | 帶格式複製與退回純文字 |
| `web/src/components/NewsletterPreview.tsx`（新） | 用 React 元素畫預覽 |
| `web/src/pages/NewsletterPage.tsx`（新） | 頁面 |
| `web/src/nav.ts`、`web/src/App.tsx`、`web/src/lib/types.ts`（改） | 開放選單、路由、型別 |
| `tests/e2e_seed.py`、`web/e2e/newsletter.spec.ts`（改／新） | e2e |

## 共用介面（每個 task 都照這裡）

**讀者代號**（網址用英文）：`READER_KEYS = {"sales": "業務", "rd": "研發", "pm": "PM", "ceo": "主管"}`；標題用 `READER_TITLES = {"業務": "業務", "研發": "研發（R&D）", "PM": "產品經理（PM）", "主管": "高階主管"}`。

**API JSON**（後端產生、前端讀）：

```
GET /api/newsletter →
{"issue_date": "2026-12-01", "adopted_total": 12,
 "readers": [ReaderState × 4，順序 sales, rd, pm, ceo],
 "excluded": [{"id": 7, "title": "…", "reason": "近似重複（和 #6 重複）", "reader": null}]}

ReaderState = {"key": "sales", "reader": "業務", "title": "業務",
  "planned": [{"id": 4, "title": "…", "score": 3}],
  "draft": null | {"markdown": "…", "edited": bool, "check": "ok" | "needs_review",
                   "check_note": str | null, "generated_at": "…Z", "updated_at": "…123Z", "stale": bool}}

PUT /api/newsletter/{key}/generate  body {}                           → {"reader": ReaderState, "warnings": [str]}
PUT /api/newsletter/{key}           body {"markdown": str, "updated_at": str} → {"reader": ReaderState}
```

`updated_at` 帶毫秒（`iso_utc(..., timespec="milliseconds")`），用來偵測衝突。`edited` = `markdown != ai_markdown`。`stale` = 存的 `report_ids` 和目前 `planned` 的 id 不同。

**未放入原因**（固定字串）：`還沒有摘要`、`相關度不是高或中`、`近似重複（和 #{n} 重複）`、`內容不足`、`摘要需人工確認`、`沒有讀者給 2 分以上`、`超過每份 {n} 篇上限`（這一項 `reader` 填讀者名，其他填 null）。

**動態紀錄 step**：`newsletter`（每次 AI 呼叫，由 llm.py 寫）、`newsletter_result`（每次產生請求一筆，含拒絕）、`newsletter_edit`（每次存修改）。

**Markdown 格式**（`render_markdown` 產生，前端轉換器只需支援這些：`#`／`##`／`###` 標題、`- ` 清單、`**粗體**`、`[文字](網址)`、空行分段）：

```
# 業務電子報（2026-12-01）

給誰：業務

## 本期重點

- {highlight}

## 推薦報告

### {title}

發布單位：{publisher 或 source_domain}｜發布日期：{YYYY-MM-DD 或「未標示」}

標示：僅依搜尋摘要、僅限內部使用        ← 沒有標示就整行不出現

**為什麼要看：**{why}

{summary}

[原文連結]({final_url 或 url})
```

沒有可放的報告時：標題、「給誰」，再加一行 `本期沒有適合這類讀者的採用報告。`。這種情況不呼叫 AI。

---

### Task B1：資料表、設定、分配與 Markdown（不呼叫 AI）

**Files:**
- Create: `config/newsletter.toml`, `src/mir/newsletter.py`, `tests/test_newsletter.py`
- Modify: `src/mir/settings.py`（照 `EnglishSettings` 的寫法，約 327 行）, `src/mir/db.py`, `src/mir/api/database.py:28-29`

**Interfaces:**
- Consumes: `curation.adopted_report_ids(session) -> list[int]`、`quality.newsletter_eligible(r) -> bool`、`summarize.listed_readers(readers) -> list`、`settings.load_summarize_settings().banned_reason_phrases`
- Produces:
  - `NewsletterSettings`（frozen dataclass）：`prompts: dict[str, str]`（讀者名 → prompt 檔名）、`input_prompt: str`、`retry_prompt: str`、`effort: str`、`max_output_tokens: int`、`max_reports_per_reader: int`、`max_cost_usd_per_day: float`、`highlights_min: int`、`highlights_max: int`、`why_max_chars: int`、`summary_max_chars: int`
  - `load_newsletter_settings(path=NEWSLETTER_SETTINGS_PATH) -> NewsletterSettings`
  - `db.NewsletterDraft`（表 `newsletter_drafts`）：`reader` String PK（讀者名）、`report_ids` JSON、`ai_markdown` Text、`markdown` Text、`check` String、`check_note` Text nullable、`prompt_version` String、`cost_usd` Float、`generated_at`、`generated_by`、`updated_at`、`updated_by`
  - `newsletter.READER_KEYS`、`READER_TITLES`、`SNIPPET_LABEL = "僅依搜尋摘要"`、`INTERNAL_LABEL = "僅限內部使用"`
  - `@dataclass(frozen=True) Excluded(report_id: int, title: str, reason: str, reader: str | None)`
  - `@dataclass(frozen=True) Plan(by_reader: dict[str, list[int]], scores: dict[tuple[str, int], int], excluded: list[Excluded])`
  - `plan_newsletters(session, settings: NewsletterSettings) -> Plan`
  - `render_markdown(reader: str, issue_date: date, highlights: list[str], items: list[tuple[Report, str, str]]) -> str`（items 是 (報告, why, summary)，照分配順序）
  - `reader_state(session, reader: str, plan: Plan) -> dict`（ReaderState JSON；Task B3 用）

設定值：`max_reports_per_reader = 8`、`max_cost_usd_per_day = 2.0`、`effort = "medium"`、`max_output_tokens = 16000`、`highlights_min = 3`、`highlights_max = 5`、`why_max_chars = 80`、`summary_max_chars = 150`（2026-12-02 實測後改為：給 AI 的目標 `why_target_chars = 80`、`summary_target_chars = 150`，檢查上限 `why_max_chars = 100`、`summary_max_chars = 220`，見 DECISIONS）；prompts `業務 = "newsletter_sales_v1"`、`研發 = "newsletter_rd_v1"`、`PM = "newsletter_pm_v1"`、`主管 = "newsletter_ceo_v1"`。

排序規則（每位讀者）：分數 3 且 `primary_reader == reader` → 分數 3 → 分數 2（含 None）；同級依 `published_at` 新到舊（None 排最後），再依 id 小到大。取前 `max_reports_per_reader` 篇。

- [ ] **Step 1：寫會失敗的測試**（`tests/test_newsletter.py`，用 `tmp_path` SQLite，照 `tests/test_summarize_en.py:69-100` 的 `engine`、`add` 寫法，直接插 `ReportCuration(decision="adopted")`）
  - `test_only_adopted_reports_are_planned`：未決定、不採用的不出現在任何讀者。
  - `test_excluded_reasons`：分別造未摘要、相關度低、`duplicate_of=6`、內容不足、`summary_check="needs_review"`、四位讀者都 1 分的報告，`plan.excluded` 的 reason 依序等於上面的固定字串（含 `近似重複（和 #6 重複）`）。
  - `test_score_order_and_cap`：研發 10 篇（3 分且主要讀者 1 篇、3 分 4 篇、2 分 5 篇），`by_reader["研發"]` 長度 8，第一篇是主要讀者那篇；最後 2 篇的 `excluded` reason 是 `超過每份 8 篇上限`，`reader == "研發"`。
  - `test_score_none_counts_as_two`：`readers=[{"reader":"PM","reason":"…"}]`（沒有 score）會被放進 PM，排在 3 分之後。
  - `test_render_markdown_labels_and_links`：snippet_only 加 internal_only 的報告，輸出含 `標示：僅依搜尋摘要、僅限內部使用`、`[原文連結](https://…)`；沒有標示的報告沒有 `標示：` 行；`published_at=None` 寫 `未標示`；`publisher=None` 用 `source_domain`。
  - `test_render_markdown_empty`：items 為空時輸出等於固定的三段文字。
  - `test_config_file_loads`：讀真的 `config/newsletter.toml`，四位讀者都有 prompt，`max_reports_per_reader == 8`。
  - `test_bad_config_names_key`：`max_reports_per_reader = 0` 時 `SettingsError` 訊息含檔名和鍵名。
  - `test_migrate_adds_newsletter_table`：舊結構資料庫（沒有 `newsletter_drafts`）`check_schema` 拒絕，`migrate` 後通過（照 `tests/test_curate_api.py:92-230`）。
- [ ] **Step 2：跑測試確認失敗** — `.\.venv\Scripts\python.exe -m pytest tests/test_newsletter.py -q`，預期 ImportError／FAIL。
- [ ] **Step 3：實作** 上面 Produces 的每一項。`reader_state` 的 `stale` 比較存的 `report_ids` 和 `plan.by_reader[reader]`（順序也算）。
- [ ] **Step 4：跑測試確認通過**，再跑全部 pytest（`-q`），預期全部通過。
- [ ] **Step 5：Commit** — `feat(s22): newsletter table, settings, planning and markdown`

### Task B2：AI 產生與存修改（`newsletter.py`）

**Files:**
- Create: `src/mir/prompts/newsletter_sales_v1.md`, `newsletter_rd_v1.md`, `newsletter_pm_v1.md`, `newsletter_ceo_v1.md`, `newsletter_v1_input.md`, `newsletter_v1_retry.md`
- Modify: `src/mir/newsletter.py`, `tests/test_newsletter.py`

**Interfaces:**
- Consumes: Task B1 全部；`llm.call_sonnet(..., step="newsletter", json_schema=, cache_system=True, timeout=120, max_retries=1)`、`llm.has_api_key()`、`prompts.load_prompt`、`prompts.neutralize_tags`、`summarize.parse_output`、`summarize.unsupported_numbers`；鎖與花費的寫法照 `src/mir/summarize_en.py:131-332`
- Produces:
  - `NewsletterOutput`（Pydantic，`extra="forbid"`）：`highlights: list[str]`、`items: list[ItemOut]`；`ItemOut`：`report_id: int`、`why: str`、`summary: str`；和它對應的 JSON schema dict
  - 錯誤類別：`NewsletterError`（502）、`UnknownReader`（404）、`Busy`（409）、`OverBudget`（429）、`NoApiKey`（501）、`Conflict`（409）、`TooLong`（422）、`NoDraft`（404）；每個有 `.status`
  - `check_output(out: NewsletterOutput, planned: list[Report], settings: NewsletterSettings, banned: tuple[str, ...]) -> list[str]`
  - `generate(reader_key: str, *, settings, banned, engine, write_engine, write_session, by: str, client=None, now=None) -> dict`（回 `{"reader": ReaderState, "warnings": [...]}`）
  - `save_edit(reader_key: str, markdown: str, updated_at: str, *, engine, write_session, by: str, settings, now=None) -> dict`
  - `MAX_MARKDOWN_CHARS = 50_000`

prompt 規則：
- 四份 system prompt 各寫該讀者想知道什麼。用路線圖 v2 §5.1 和 `summarize_v4.md:49-54` 的定義：業務看商機，研發看技術趨勢，PM 看競品與產品機會，主管看市場趨勢與重大決策。
- 共同規則：只能寫輸入裡的報告；數字只能用該篇 `key_numbers`；不寫標題、連結、日期；回傳的 `items` 順序和 id 要等於輸入；繁體中文。
- input 用 `$reader $title_list $reports`。每篇放進 `<report id="…">`，內容是 title、publisher、published、summary、key_points、key_numbers、這位讀者的分數與理由，全部先過 `neutralize_tags`。

`check_output` 的問題字串（重寫 prompt 會用到）：
- `報告編號應該是 {預期}，回答的是 {實際}`
- `本期重點要 {min}–{max} 點，回答 {n} 點`
- `#{id} 為什麼要看超過 {n} 字`
- `#{id} 摘要超過 {n} 字`
- `#{id} 為什麼要看用了禁用說法「{p}」`
- `#{id} 數字「{n}」不在這篇的關鍵數據中`：每篇的 why＋summary 只對照該篇 `key_numbers` 的 value 和 quote。
- `本期重點的數字「{n}」不在任何一篇的關鍵數據中`：重點對照所有篇的 key_numbers。

`generate` 流程：
1. 讀者代號錯 → `UnknownReader`。
2. 用 `plan_newsletters` 算出這份要放的報告。0 篇 → 不呼叫 AI，直接存空白版本，`check="ok"`，`cost_usd=0`。
3. 依序檢查 `has_api_key`、花費上限（最近 24 小時 step `newsletter` 的 `cost_usd` 合計）、鎖（`acquire(blocking=False)`，拿不到 → `Busy`）。鎖一定在 `finally` 放掉。
4. 呼叫 AI 一次，用 `check_output` 檢查。有問題就用 retry prompt 重寫一次；重寫前再檢查一次花費。
5. 仍有問題 → `check="needs_review"`，`check_note` 用「；」把問題連起來。
6. 用 `write_session` 存 `ai_markdown = markdown = render_markdown(...)`，同一交易寫 `newsletter_result`。
7. 拒絕也寫 `newsletter_result`，帶 error。

`save_edit` 流程：
1. 長度超過上限 → `TooLong`；沒有這份 → `NoDraft`。
2. 存的 `updated_at`（毫秒字串）和 body 的不同 → `Conflict`。
3. 更新 `markdown`、`updated_at`、`updated_by`，同一交易寫 `newsletter_edit`。

- [ ] **Step 1：寫會失敗的測試**（FakeClient 照 `tests/test_summarize_en.py:43-67`）
  - `test_generate_builds_from_planned_reports_only`：FakeClient 回傳合法 JSON。存的 markdown 只出現採用報告的標題；未採用報告的標題和網址都不出現。
  - `test_generate_rejects_extra_report_then_flags`：兩次回答都多一個 id → `check == "needs_review"`，`check_note` 含 `報告編號應該是`，FakeClient 共 2 次呼叫。
  - `test_unsupported_number_rewrites_once`：第一次 why 含 `45%`（不在 key_numbers），第二次合法 → `check == "ok"`，共 2 次呼叫。retry prompt 含 `#{id} 數字「45%」不在這篇的關鍵數據中`。
  - `test_highlight_number_checked_against_all_reports`
  - `test_banned_phrase_in_why_is_a_problem`
  - `test_empty_reader_makes_no_ai_call`：業務 0 篇，FakeClient 0 次呼叫，markdown 是空白版本。
  - `test_busy_when_locked` → `Busy`；`test_lock_released_after_ai_error`：第一次 FakeClient 丟錯得到 `NewsletterError`，第二次正常成功。
  - `test_over_budget`：先寫一筆 step `newsletter`、`cost_usd=2.0` 的紀錄 → `OverBudget`，而且有 `newsletter_result` error 紀錄。
  - `test_no_api_key` → `NoApiKey`。
  - `test_save_edit_conflict`：用舊的 `updated_at` 存 → `Conflict`；用目前的 → 成功，`edited` 為真，有 `newsletter_edit` 紀錄。
  - `test_save_edit_too_long` → `TooLong`。
  - `test_regenerate_resets_edit`：存修改後再產生，`markdown == ai_markdown`，`edited` 為假。
- [ ] **Step 2：跑測試確認失敗**。
- [ ] **Step 3：寫 prompt 檔與實作**。
- [ ] **Step 4：跑 `tests/test_newsletter.py`，再跑全部 pytest，預期全部通過**。
- [ ] **Step 5：Commit** — `feat(s22): newsletter generation with number check and edits`

### Task B3：API 路由

**Files:**
- Create: `src/mir/api/routes_newsletter.py`, `tests/test_newsletter_api.py`
- Modify: `src/mir/api/app.py:23,142-146`, `tests/test_api.py:30-32`（`WRITE_ROUTES` 加兩條 PUT）, `tests/test_web_routes.py:471` 附近同一組路由清單

**Interfaces:**
- Consumes: Task B2 的 `generate`、`save_edit`、錯誤類別；Task B1 的 `plan_newsletters`、`reader_state`；寫法照 `src/mir/api/routes_english.py`（`app.state.llm_client`、設定 lazy 載入、錯誤轉 `HTTPException(exc.status)`）
- Produces: `GET /api/newsletter`、`PUT /api/newsletter/{reader_key}/generate`、`PUT /api/newsletter/{reader_key}`（JSON 見「共用介面」）；`register(app)`

路由細節：
- `reader_key` 用 `Literal["sales","rd","pm","ceo"]`；其他值回 404，不回 422。
- body model 一律 `extra="forbid"`；`markdown` 最長 `MAX_MARKDOWN_CHARS`。
- GET 只要 `require_session`；兩個 PUT 要 `require_session`、`require_same_origin`、`require_json`。

- [ ] **Step 1：寫會失敗的測試**（fixtures 照 `tests/test_curate_api.py:234-310`：`make_client`、`add_report`、`CSRF`；採用用 `PUT /api/reports/{id}/decision`）
  - `test_get_requires_login`（401）、`test_put_requires_csrf_header`（403）、`test_put_requires_json`。
  - `test_get_lists_planned_and_excluded`：4 個讀者照 sales, rd, pm, ceo 順序；`excluded` 含原因；`adopted_total` 正確。
  - `test_generate_then_get_shows_draft`（`app.state.llm_client = FakeClient(...)`）。
  - `test_stale_after_adoption_changes`：產生後再採用一篇研發 3 分的報告 → GET 該讀者 `stale == true`。
  - `test_unknown_reader_404`、`test_edit_conflict_409`、`test_edit_too_long_422`、`test_busy_409`、`test_over_budget_429`、`test_no_key_501`、`test_ai_failure_502`。
  - `test_only_known_routes_write` 通過（`WRITE_ROUTES` 已加）。
  - `test_trailing_slash_404`：`/api/newsletter/` 回 404。
- [ ] **Step 2：跑測試確認失敗**。
- [ ] **Step 3：實作 `routes_newsletter.py`，在 `app.py` 註冊**。
- [ ] **Step 4：跑全部 pytest，預期全部通過**。
- [ ] **Step 5：Commit** — `feat(s22): newsletter API routes`

### Task F1：前端工具（不碰頁面；可和 B1 同時做）

**Files:**
- Create: `web/src/lib/timeout.ts`, `web/src/lib/newsletterMarkdown.ts`, `web/src/lib/clipboard.ts`, `web/src/components/NewsletterPreview.tsx` 和各自的 `*.test.ts(x)`
- Modify: `web/src/components/CurationControls.tsx:21-48`（`withTimeout` 搬出去，行為不變）, `web/src/lib/types.ts`（加 `NewsletterState`、`ReaderState`、`NewsletterDraft`、`ExcludedReport`，欄位照「共用介面」）

**Interfaces:**
- Produces:
  - `withTimeout<T>(run: (signal: AbortSignal) => Promise<T>, ms: number, label: string): Promise<T>`：逾時丟 `ApiError(0, TIMEOUT_MESSAGE)` 並 `console.error`。`SAVE_TIMEOUT_MS`、`TIMEOUT_MESSAGE` 從這裡匯出，`CurationControls` 改成 import。
  - `type Inline = {t:"text",v:string} | {t:"strong",v:string} | {t:"link",text:string,href:string}`；`type Block = {t:"h",level:1|2|3,inl:Inline[]} | {t:"p",inl:Inline[]} | {t:"ul",items:Inline[][]}`
  - `parseNewsletter(md: string): Block[]`；`toHtmlFragment(blocks: Block[]): string`；`toHtmlDocument(blocks: Block[], title: string): string`（含 `<meta charset="utf-8">` 和少量內嵌樣式）
  - `copyRich(html: string, text: string): Promise<"rich" | "plain">`：有 `ClipboardItem` 就寫 text/html 加 text/plain，失敗或不支援就 `writeText(text)` 回 `"plain"`，再失敗就丟錯。
  - `<NewsletterPreview blocks={Block[]} />`

- [ ] **Step 1：寫會失敗的測試**
  - `parseNewsletter`：範例 Markdown（照「共用介面」格式）解析出 h1、h2、ul、h3、p、strong、link。
  - 跳脫：`<script>alert(1)</script>` 在 `toHtmlFragment` 裡變成 `&lt;script&gt;`；`"`、`&` 也跳脫。
  - 危險連結：`[x](javascript:alert(1))` 解析成純文字 `x`，HTML 裡沒有 `href`，預覽裡沒有 `<a>`。
  - 預覽：`NewsletterPreview` 的連結有 `target="_blank"`、`rel="noopener noreferrer"`；畫面上看得到原文的 `<b>` 字樣（是文字，不是元素）。
  - `copyRich`：假 `navigator.clipboard.write` 收到兩種格式；沒有 `ClipboardItem` 時呼叫 `writeText` 回 `"plain"`。
  - `withTimeout`：假計時器，逾時丟 `ApiError` status 0。`CurationControls` 既有測試照常通過。
- [ ] **Step 2：`cd web; npm test` 確認新測試失敗**。
- [ ] **Step 3：實作**。
- [ ] **Step 4：`npm test`、`npm run build` 全部通過**。
- [ ] **Step 5：Commit** — `feat(s22): newsletter markdown, preview, clipboard helpers`

### Task F2：電子報頁

**Files:**
- Create: `web/src/pages/NewsletterPage.tsx`, `web/src/pages/NewsletterPage.test.tsx`
- Modify: `web/src/nav.ts:13`（`open: true`）, `web/src/App.tsx`（`<Route path="newsletter" …>`）, `web/src/components/Sidebar.test.tsx:34`

**Interfaces:**
- Consumes: Task F1 全部；`apiFetch`、`saveBlob`（`web/src/lib/api.ts`）；API JSON 見「共用介面」
- Produces: `NewsletterPage`；常數 `GENERATE_TIMEOUT_MS = 300_000`

頁面：
- 開頭：說明「只用已採用的報告；系統不寄信，複製後自己寄」。按鈕「產生四份電子報」依序對四個讀者呼叫 generate，每份顯示「產生中…／完成／失敗：訊息」。
- 分頁：業務／研發（R&D）／產品經理（PM）／高階主管。分頁上的狀態標籤：未產生、需人工確認、已修改、建議重新產生。
- 分頁內容：
  - 「放入的報告」清單：標題連到 `/reports/:id`，附分數。
  - `needs_review` 時顯示紅框 `check_note`；`stale` 時顯示黃框「採用的報告有變動，建議重新產生」。
  - 編輯框（textarea）和預覽：寬螢幕並排，窄螢幕用「編輯／預覽」切換。
  - 按鈕：儲存修改（沒改動時停用）、複製、下載 HTML、下載 Markdown、重新產生這份。
  - 檔名 `newsletter-{key}-{issue_date}.html`／`.md`。
- 頁尾：「未放入的採用報告」清單（標題、原因、讀者）。
- 重新產生或「產生四份」時，若有任何一份 `edited` 或有沒儲存的修改，先顯示頁面內確認列「重新產生會蓋掉你的修改」，按「確定重新產生」才送出。
- 每個分頁各自保留沒儲存的編輯內容，切換分頁不會遺失。有沒儲存的修改時，`beforeunload` 提醒。
- 儲存回 409 時顯示「這份已在別處更新，請重新整理後再改」，保留使用者的文字，不覆蓋。
- 複製成功顯示「已複製（帶格式）」或「已複製（純文字：這個瀏覽器不支援帶格式）」；失敗時用 `role="alert"` 顯示「複製失敗，請在預覽中手動選取複製」。
- 逾時：generate 用 `GENERATE_TIMEOUT_MS`，儲存用 `SAVE_TIMEOUT_MS`，都透過 `withTimeout`。

- [ ] **Step 1：寫會失敗的測試**（`installFetch`、`renderApp("/newsletter")`；`vi.mock` `saveBlob`）
  - 選單「電子報」可點，`/newsletter` 顯示四個分頁。
  - 產生四份：依序送 4 個 PUT，每個都帶 `X-MIR-Request`，完成後預覽出現標題。
  - 產生失敗（501）顯示後端 `detail` 和 `role="alert"`，其他三份照常進行。
  - 有修改時按重新產生 → 先出現確認列；按取消不送出 PUT。
  - 切換分頁再回來，沒儲存的文字還在；儲存送出 `{markdown, updated_at}`。
  - 儲存 409 → 顯示衝突訊息，文字保留。
  - 下載 HTML、Markdown 用正確的檔名呼叫 `saveBlob`，HTML 內容是跳脫過的。
  - `stale`、`needs_review` 的提示框出現；「未放入」清單出現原因。
  - 產生逾時（假計時器）→ 顯示「伺服器太久沒有回應」。
- [ ] **Step 2：`npm test` 確認失敗**。
- [ ] **Step 3：實作頁面、選單、路由**。
- [ ] **Step 4：`npm test`、`npm run build` 全部通過**。
- [ ] **Step 5：Commit** — `feat(s22): newsletter page`

### Task E1：e2e、文件

**Files:**
- Modify: `tests/e2e_seed.py`（加一份研發的 `NewsletterDraft`，內容寫死，含一個連結和一行 `<b>x</b>`；採用 #1、#4）, `CLAUDE.md`（資料夾結構加 `newsletter.py`、`routes_newsletter.py`、`config/newsletter.toml`、前端新檔；程式慣例加一行電子報規則）, `docs/memory/STATUS.md`, `docs/memory/DECISIONS.md`（使用者 4 個決定）, `docs/planning/ROADMAP.md`（s22 列）
- Create: `web/e2e/newsletter.spec.ts`

- [ ] **Step 1：寫 e2e**（Chromium、WebKit）
  - 開 `/newsletter`：研發分頁顯示種子內容，`<b>x</b>` 是文字。
  - 修改後儲存，重新整理，內容還在。
  - 下載 Markdown，檔名正確。
  - 按「重新產生這份」：e2e 後端沒有 key，畫面顯示 501 的訊息。
  - 「未放入」清單有 #7（近似重複）。
- [ ] **Step 2：依序跑全部**：`pytest -q` → `npm test` → `npm run build` → `npm run e2e`（一個跑完才跑下一個），全部通過。
- [ ] **Step 3：Commit** — `test(s22): newsletter e2e; docs`

---

## 執行方式（照 CLAUDE.md 第 9 條）

- 經理是 Claude，只分配工作、審查、merge。worker 用 Sonnet，每個在自己的 worktree，一件事一個 worker。
- 順序：
  1. B1 和 F1 同時做（2 個 worker）。
  2. B2 → B3。
  3. F2：B3 的 JSON 定好後就可以開始，不用等 B3 merge。
  4. E1。
- 每個 task 做完，開一次唯讀 reviewer，通過才 merge；進度寫在 `docs/planning/ROADMAP.md`。
- 花費：開發和測試都用假 client，不花 API 錢。

## 驗證

1. 自動測試：pytest、Vitest、build、e2e 依序全過；`WRITE_ROUTES` 測試過；commit 前掃描 `.env`、`*.db`、`sk-ant-`、`tvly-`。
2. 實測，要先問使用者：
   - 在本機資料庫複本上採用約 10 篇，按「產生四份電子報」。花費約 US$0.3–0.5，用本機 `.env` 的 key。
   - 對照三個完成標準：四份角度明顯不同；只出現被採用的報告；數字檢查 `ok`。
   - 產生的四份放進 `docs/evidence/`。
3. 部署，要先問使用者：
   - 打 `-CodeOnly` 包，跑 `verify_deploy_bundle.py --browser`，照部署文件第 11 節更新伺服器。
   - 11.4 的 migrate 會新增 `newsletter_drafts` 表。
   - client 在 Mac Safari 試一次：產生、修改、複製貼到郵件、下載。
