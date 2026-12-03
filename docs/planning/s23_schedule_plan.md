# s23 設定與排程 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 「設定」頁（排程時間、主題開關、每月 AI 花費上限、每次執行上限、立即執行一次），伺服器依設定每週自動跑一次蒐集流程，最後只重試可重試的擷取失敗；本月 AI 花費到上限就停止呼叫 AI，並在儀表板顯示。

**Architecture:** 設定存在報告資料庫的新表 `app_settings`，預設值來自 `config/schedule.toml`。排程器是 API 程序裡的一條背景執行緒（`MIR_SCHEDULER=true` 才啟動），每 60 秒檢查一次。到時間就在 `scheduled_runs` 表記一筆，再開子程序 `python -m mir scheduled-run --row N` 跑整條流程。伺服器睡著時程序暫停，醒來後執行緒看到錯過的那一次就補跑（只補最近的一次）。外部免費定時服務在排程時間打 `/api/health` 叫醒伺服器。每月上限的檢查放在 `llm._call`，所有 AI 呼叫都經過這裡，所以篩選、摘要、電子報、英文版都會被擋。關鍵字 Excel 在打包時轉成 `data/keywords.json` 上伺服器（不含備註、不含停用主題）。

**Tech Stack:** Python 3.14、FastAPI、SQLAlchemy、zoneinfo（`tzdata` 已在 requirements）、httpx/httpcore；React 19、TypeScript、Vitest、Playwright。

**Spec:** `docs/planning/PROMPTS_ClaudeCode.html` s23（第 90 行）、`docs/planning/ROADMAP_市場情資自動化系統_v2.md` 第 7 節「設定」列、`docs/memory/DECISIONS.md` 2026-11-12（retry 規則）與 2026-11-28（伺服器資料庫），加上下面兩節。

## Context

s22 完成，伺服器已有挑選、電子報。s23 要讓系統自己定時蒐集，不靠人按，也不靠使用者的電腦。完成標準（PROMPTS s23）：改設定後，下次執行有生效。

## 使用者的決定（2026-12-03）

1. 蒐集在伺服器 Agent37 上跑。
2. 關鍵字清單：打包時把 Excel 轉成 JSON 放進部署包，Excel 本身不上傳。主題開關存在伺服器資料庫，更新程式不會蓋掉。
3. 睡眠：用外部免費定時服務（例如 cron-job.org）在排程時間叫醒伺服器；伺服器醒來時也會補跑錯過的那一次。
4. 每週一次，每月 AI 花費上限 US$10（包含篩選、摘要、電子報、英文版）。
5. 今晚（2026-12-03）只做不花錢的部分：不做花錢的實測、不連 Agent37、不 push。

## Claude 的建議（小選擇，先照這樣做，等使用者確認）

| # | 選擇 | 建議值 | 原因 |
|---|---|---|---|
| C1 | 預設排程 | 關閉；開啟後每週一 03:00（台灣時間） | 部署後要使用者自己打開，不會一上線就花錢 |
| C2 | 預設啟用主題 | 只有 P1（35 個），P2、P3 預設關 | 一次約 105 次 Tavily，每月約 420 次，在免費額度約 1,000 次以內 |
| C3 | 每次 Tavily 搜尋上限 | 150 次 | 全部 59 個主題約 180 次，要開更多主題時才需要調 |
| C4 | 每次 AI 花費上限 | US$3 | P1 一次約 US$2；4 次就到每月 US$10，留一點給電子報 |
| C5 | 排程執行處理以前留下的報告 | 是（`all_pending=True`），受每次上限限制 | 以前待摘要的 112 篇「中」會在每週上限內慢慢補完；上限到了就停，下週接著做 |
| C6 | 「同一篇最多 3 次」的意思 | 第一次失敗後最多再重試 3 次；第 3 次重試仍失敗就標「永久失敗」 | DECISIONS 2026-11-12 沒寫清楚是不是含第一次 |
| C7 | 可重試的失敗 | `timeout after …`、`network error: …`、`HTTP 5xx` | DECISIONS 2026-11-12：只重試逾時、5xx、連線錯誤 |
| C8 | 排程剛打開或改時間時 | 只跑設定之後才到的時間點，不補跑設定之前的 | 避免一打開就立刻跑 |
| C9 | 「立即執行一次」按鈕 | 有；伺服器要 `MIR_SCHEDULER=true`、有 Tavily key、本月沒超過上限才能按 | 方便測試和展示；本機開發、e2e 不可能誤觸花錢 |
| C10 | 每月怎麼算 | 台灣時間每月 1 日 00:00 起，只加總 AI 呼叫本身的紀錄（`activity_log.source` 是 `claude-` 開頭） | 各步驟的合計列也有 `cost_usd`，全部加起來會重複算 |
| C11 | 超過每月上限時 | AI 呼叫在送出前就拒絕，記一筆動態紀錄；設定頁和即時動態頁上方顯示紅字 | PROMPTS s23：停止呼叫 AI 並在儀表板顯示 |
| C12 | DNS rebinding（ROADMAP 規定排程前要修） | s23 一起修：連線時用剛檢查過的 IP，保留 Host 與 TLS SNI | 伺服器開始自己抓網頁前必須修 |
| C13 | PDF 子程序記憶體上限 | Linux 上用 `resource.setrlimit(RLIMIT_AS)`，1,024 MB（`config/extract.toml`），Windows 不設 | ROADMAP「s23 排程時評估」 |
| C14 | keywords.json 內容 | 啟用主題（id、類別、中英文名稱、關鍵字、優先級、產品線、讀者）、產品線錨點、排除規則、查詢規則；不放備註（note 存空字串） | 使用者決定只帶需要的內容 |

## Global Constraints

- 硬性規則 1–9 全部適用。API key 只在 `.env`；`TAVILY_API_KEY`、`ANTHROPIC_API_KEY` 不能出現在 commit、紀錄、畫面。
- 呼叫 AI 只透過 `llm.py`。測試用假 client、假 Tavily、`tmp_path` SQLite；不連網、不花錢。
- 時間：排程用台灣時間（`ZoneInfo("Asia/Taipei")`）；資料庫存 UTC naive（和現有表一樣）；API 回傳用 `mir.api.timefmt.iso_utc`。
- 資料庫新表：`db.py` 加 model，`api/database.py` 的 `REQUIRED_TABLES` 加上，`python -m mir.api migrate` 會建；新欄位一律可為空。
- 寫入路由：`require_session` → `require_same_origin` → `require_json`；寫入專用 engine；修改和動態紀錄在同一交易；同步改 `tests/test_api.py` 的 `WRITE_ROUTES`。
- 可調的數值放 `config/schedule.toml`，由 `settings.py` 讀取並驗證。
- 前端：呼叫後端只透過 `web/src/lib/api.ts`；錯誤顯示在畫面（`role="alert"`）並 `console.error`；請求有逾時（存檔 30 秒，`SAVE_TIMEOUT_MS`）；受控勾選框用 `key` 帶目前的值並加 `autoComplete="off"`；不用 `dangerouslySetInnerHTML`；不新增 npm 套件。
- 部署包：`data/keywords.json` 要進包；key 掃描規則不放寬（`set_server_ai_key.py` 裡的 key 開頭照舊在執行時組出來）。
- worker 一律 Sonnet，最多同時 3 個，各自 worktree；pytest、Vitest、e2e 一個跑完才跑下一個；不花錢、不連 Agent37、不 push。

## Review Focus

1. 排程剛打開，本週的時間點已經過了：不能立刻跑（C8）。測試在 Task P1 `test_slot_before_schedule_change_is_not_due`。
2. 伺服器在執行中重開或程序被殺：`scheduled_runs` 那筆一直是 running，之後永遠 409。啟動時要標成 `interrupted`。測試在 Task P1 `test_reap_marks_dead_pid_interrupted`。
3. 每月花費重複計算：步驟合計列和執行合計列也有 `cost_usd`。測試在 Task S1 `test_month_spent_counts_only_ai_call_rows`。
4. 兩個分頁同時存設定：後存的拿到 409，不能靜默蓋掉。測試在 Task A1 `test_put_settings_stale_updated_at_409`。
5. DNS 第一次回公開 IP、連線時回內網 IP：不能連到內網。測試在 Task R1 `test_rebinding_never_connects_to_internal_ip`。

---

## 檔案

| 檔案 | 責任 |
|---|---|
| `src/mir/keywords.py`（改） | KeywordConfig 與 dict 互轉、讀寫 keywords.json、`load_pipeline_keywords()` |
| `scripts/bundle_tools.py`、`scripts/make_deploy_bundle.ps1`、`scripts/verify_deploy_bundle.py`（改） | 打包時產生並檢查 `data/keywords.json` |
| `scripts/set_server_ai_key.py`（改） | 多支援 `--name TAVILY_API_KEY` |
| `deploy/.env.server.example`（改） | `MIR_KEYWORDS`、`MIR_SCHEDULER`；改掉「伺服器不呼叫 AI 和搜尋」的過時說明 |
| `config/schedule.toml`（新）、`src/mir/settings.py`（改） | 預設值與驗證 |
| `src/mir/db.py`、`src/mir/api/database.py`（改） | 表 `app_settings`、`scheduled_runs`；`reports` 新欄位 `extract_retries`、`extract_gave_up` |
| `src/mir/app_settings.py`（新） | 讀寫設定、決定本次跑哪些主題 |
| `src/mir/budget.py`（新） | 本月花費、每月上限 |
| `src/mir/llm.py`（改） | 呼叫前檢查每月上限 |
| `src/mir/summarize_en.py`、`src/mir/newsletter.py`（改） | 每月上限回 429 |
| `src/mir/extract.py`、`config/extract.toml`（改） | 重試規則、DNS rebinding、PDF 記憶體上限 |
| `src/mir/scheduler.py`（新） | 時間點計算、開始執行、清掉中斷的、背景執行緒 |
| `src/mir/scheduled_run.py`（新）、`src/mir/__main__.py`（改） | `python -m mir scheduled-run --row N` |
| `src/mir/api/config.py`、`src/mir/api/app.py`（改） | `MIR_SCHEDULER`、啟動時清理並開執行緒 |
| `src/mir/api/routes_settings.py`（新） | GET／PUT 設定、PUT 立即執行 |
| `web/src/pages/SettingsPage.tsx`（新）、`web/src/nav.ts`、`web/src/App.tsx`、`web/src/lib/types.ts`、`web/src/lib/api.ts`（若需要）、`web/src/pages/ActivityPage.tsx`（改） | 設定頁、開放選單、超過上限的紅字 |
| `tests/test_keywords_json.py`、`tests/test_budget.py`、`tests/test_app_settings.py`、`tests/test_extract_retry.py`、`tests/test_scheduler.py`、`tests/test_settings_api.py`（新） | pytest |
| `tests/e2e_seed.py`、`web/playwright.config.ts`、`web/e2e/settings.spec.ts` | e2e |
| `docs/planning/deploy_agent37.md`、`CLAUDE.md`、`docs/memory/*`、`docs/planning/ROADMAP.md` | 文件 |

## 共用介面（每個 task 都照這裡）

```python
# settings.py
@dataclass(frozen=True)
class ScheduleSettings:
    timezone: str                 # "Asia/Taipei"
    enabled: bool                 # false
    weekday: int                  # 0 = 星期一 … 6 = 星期日；預設 0
    hour: int                     # 3
    minute: int                   # 0
    monthly_ai_budget_usd: float  # 10.0
    max_searches_per_run: int     # 150
    max_cost_usd_per_run: float   # 3.0
    default_enabled_priorities: tuple[str, ...]  # ("P1",)
    max_extract_retries: int      # 3
    check_interval_seconds: int   # 60
def load_schedule_settings(path=SCHEDULE_SETTINGS_PATH) -> ScheduleSettings

# db.py
class AppSetting(Base):      # 表 app_settings
    key: str (PK)            # 目前只有一列，key = "run"
    value: JSON
    updated_at: datetime     # UTC naive，毫秒
    updated_by: str | None
class ScheduledRun(Base):    # 表 scheduled_runs
    id: int (PK)
    trigger: str             # "schedule" | "manual"
    slot: datetime | None    # 排程時間點（UTC naive）；manual 為 None
    status: str              # "running" | "ok" | "error" | "interrupted"
    run_id: str | None       # 流程的 run_id（動態紀錄用）
    pid: int | None
    started_at: datetime
    finished_at: datetime | None
    message: str | None      # 總結或錯誤原因
    requested_by: str | None
# Report 新欄位：extract_retries: int | None；extract_gave_up: bool | None

# app_settings.py
@dataclass(frozen=True)
class RunSettings:
    enabled: bool; weekday: int; hour: int; minute: int
    monthly_ai_budget_usd: float; max_searches_per_run: int; max_cost_usd_per_run: float
    topic_enabled: dict[str, bool]   # 只存使用者改過的主題；沒有的照 default_enabled_priorities
    schedule_since: datetime | None  # 最後一次「打開排程或改時間」的 UTC naive 時間（C8）
    updated_at: datetime | None
def load_run_settings(session, defaults: ScheduleSettings) -> RunSettings
def save_run_settings(session, new: RunSettings, *, by: str, now: datetime) -> RunSettings
    # enabled 從 false 變 true，或 weekday/hour/minute 改變時，schedule_since = now；updated_at = now
def topic_is_enabled(topic, settings: RunSettings, defaults: ScheduleSettings) -> bool
def effective_topics(config: KeywordConfig, settings: RunSettings, defaults: ScheduleSettings) -> list[Topic]

# budget.py
def month_start_utc(now: datetime, tz: str = "Asia/Taipei") -> datetime   # UTC naive
def month_spent_usd(engine, now: datetime | None = None) -> float   # 只算 source LIKE 'claude-%'
def monthly_limit_usd(engine) -> float   # app_settings 的值，沒有就用 config
def budget_status(engine, now=None) -> dict   # {"month_spent_usd", "monthly_limit_usd", "exceeded"}

# llm.py
class MonthlyBudgetExceeded(LLMError)   # 訊息：「本月 AI 花費 US$x.xx 已達上限 US$y，停止呼叫 AI」

# keywords.py
KEYWORDS_JSON_ENV = "MIR_KEYWORDS"
def keyword_config_to_dict(config: KeywordConfig) -> dict          # note 一律 ""；不含 source
def keyword_config_from_dict(data: dict) -> KeywordConfig         # 格式錯丟 KeywordFileError（訊息不引用內容）
def write_keyword_json(config: KeywordConfig, path: Path) -> None  # 寫完立刻讀回驗證
def load_keyword_json(path: Path) -> KeywordConfig
def load_pipeline_keywords() -> KeywordConfig   # 有 MIR_KEYWORDS 就讀 JSON，否則讀 DEFAULT_PATH 的 Excel

# extract.py
def is_retryable(reason: str | None) -> bool

# scheduler.py
TZ = "Asia/Taipei"
def latest_slot(settings: RunSettings, now: datetime) -> datetime | None   # ≤ now 的最近時間點（UTC naive）；未啟用回 None
def due_slot(session, settings: RunSettings, now: datetime) -> datetime | None
    # latest_slot 存在、≥ schedule_since，而且 scheduled_runs 沒有同一個 slot → 回該 slot
class RunBusy(Exception)
def start_run(write_session, *, trigger: str, slot, by: str | None, now, spawn) -> ScheduledRun
    # 有 running 列就丟 RunBusy；否則寫列、spawn(row_id) 回 pid、存 pid、寫動態紀錄 scheduled_run_start
def reap_stale(write_session, *, alive=pid_alive, now) -> int   # running 但 pid 不在 → interrupted
def pid_alive(pid: int) -> bool
def spawn_scheduled_run(row_id: int, db_path: Path) -> int   # Popen；回 pid
class SchedulerLoop  # start()/stop()；每 check_interval_seconds 呼叫一次 tick()
```

`GET /api/settings` 回傳（Task A1 定義，F1 照這個做）：

```json
{
  "schedule": {"enabled": false, "weekday": 0, "hour": 3, "minute": 0, "timezone": "Asia/Taipei"},
  "limits": {"monthly_ai_budget_usd": 10.0, "max_searches_per_run": 150, "max_cost_usd_per_run": 3.0},
  "topics": [{"id": "MT-01", "name_zh": "…", "priority": "P1", "enabled": true}],
  "topics_error": null,
  "budget": {"month_spent_usd": 1.23, "monthly_limit_usd": 10.0, "exceeded": false},
  "scheduler_active": false,
  "has_search_key": false,
  "has_ai_key": false,
  "next_run_at": null,
  "running": false,
  "runs": [{"id": 3, "trigger": "schedule", "status": "ok", "run_id": "…", "started_at": "…Z",
            "finished_at": "…Z", "message": "…"}],
  "updated_at": "2026-12-03T03:04:05.123Z"
}
```

`PUT /api/settings` body：`{"schedule": {...不含 timezone}, "limits": {...}, "topics": {"MT-01": true, ...}, "updated_at": "…"}`。`topics` 只送有改的也可以；不認得的主題 ID 回 422。`updated_at` 和資料庫不同回 409（還沒有列時送 null）。範圍：weekday 0–6、hour 0–23、minute 0–59、monthly 0–1000、max_searches 1–1000、max_cost 0.1–50，不在範圍回 422。成功回整個 GET 的內容。

`PUT /api/settings/run-now` body `{}`：成功 202 回 `{"run": {...}}`；`MIR_SCHEDULER` 沒開 501「這台伺服器沒有開啟排程功能」；沒有 `TAVILY_API_KEY` 501「伺服器沒有設定 Tavily key」；本月超過上限 429；已有執行中 409「已經有一次蒐集在執行」。

---

### Task K1：關鍵字 JSON 與部署包（不呼叫 AI）

**Files:**
- Modify: `src/mir/keywords.py`, `src/mir/pipeline.py:128`（`load_keyword_config()` 改成 `load_pipeline_keywords()`）, `scripts/bundle_tools.py`, `scripts/make_deploy_bundle.ps1`, `scripts/verify_deploy_bundle.py`, `scripts/set_server_ai_key.py`, `deploy/.env.server.example`
- Test: `tests/test_keywords_json.py`（新），既有的 bundle 與 set key 測試檔補案例

**Interfaces:** Produces 共用介面的 keywords 部分；`bundle_tools.make_keywords_json(workbook: Path, out: Path) -> int`（回主題數）；`set_server_ai_key.py --name {ANTHROPIC_API_KEY,TAVILY_API_KEY}`（預設 ANTHROPIC，Tavily 的格式是執行時組的 `"tvly-"` 開頭）。

- [ ] **Step 1：寫會失敗的測試**
  - `test_round_trip_equal`：用程式產生的 Excel（照既有 `tests/test_keywords.py` 的寫法）讀成 config，轉 dict 再轉回來，topics、product_lines、exclusions、query_rules 全部相等（note 除外，note 是 ""）。
  - `test_json_has_no_note_and_no_disabled_topics`：Excel 有備註、有 `啟用=N` 的主題；寫出的 JSON 文字裡沒有備註的字串，也沒有停用主題的 ID。
  - `test_bad_json_raises_without_quoting`：缺 `topics` 鍵、主題缺欄位、非 UTF-8 → `KeywordFileError`，訊息不含檔案內容。
  - `test_load_pipeline_keywords_prefers_env`：設 `MIR_KEYWORDS` 指向 JSON 時讀 JSON；沒設時讀 Excel 路徑（用 monkeypatch 改 `DEFAULT_PATH`）。
  - `test_make_keywords_json_in_bundle`：`make_keywords_json` 寫出的檔能被 `load_keyword_json` 讀；`check_bundle` 對沒有 `data/keywords.json` 的包回報問題。
  - `test_set_key_tavily_name`：`--name TAVILY_API_KEY` 時遠端程式換的是 `TAVILY_API_KEY=` 那一行；格式不對不送出；輸出遮蔽 `tvly-…`。
- [ ] **Step 2：跑測試確認失敗** — `.\.venv\Scripts\python.exe -m pytest tests/test_keywords_json.py -q`
- [ ] **Step 3：實作**。JSON 格式：`{"version": 1, "topics": [...], "product_lines": [...], "exclusions": [...], "query_rules": [...], "disabled_count": 0}`，tuple 存成 list。`.env.server.example` 加：`MIR_KEYWORDS=~/mir/data/keywords.json`、`MIR_SCHEDULER=false`（註明：設定頁、排程與立即執行要 true），刪掉「No Claude or Tavily key belongs here」那句，改成「AI 和 Tavily key 用 scripts/set_server_ai_key.py 放，不要手打」。`~` 的展開和 `MIR_TOPIC_NAMES` 同一套。
- [ ] **Step 4：跑測試確認通過**，再跑全部 pytest。
- [ ] **Step 5：Commit** — `feat(s23): keyword json for the server bundle`

### Task S1：設定表、每月上限（不呼叫 AI）

**Files:**
- Create: `config/schedule.toml`, `src/mir/app_settings.py`, `src/mir/budget.py`, `tests/test_budget.py`, `tests/test_app_settings.py`
- Modify: `src/mir/settings.py`, `src/mir/db.py`（`AppSetting`、`ScheduledRun`）, `src/mir/api/database.py`（`REQUIRED_TABLES`）, `src/mir/llm.py`（`_call` 開頭）, `src/mir/summarize_en.py`, `src/mir/newsletter.py`

**Interfaces:** Produces 共用介面的 settings、db、app_settings、budget、llm 部分。summarize_en、newsletter：呼叫前先看 `budget_status(engine)["exceeded"]`，超過回各自的 `OverBudget`（429），訊息用 `MonthlyBudgetExceeded` 同一句；呼叫中途丟 `MonthlyBudgetExceeded` 也轉 429。

- [ ] **Step 1：寫會失敗的測試**
  - `test_month_spent_counts_only_ai_call_rows`：同月有 `source="claude-haiku-5-5"` 0.5、`source="claude-sonnet-5-5"` 1.0、`source=None` 的 `pipeline_step` 1.5、`filter_run` 0.5 → 1.5。
  - `test_month_start_taiwan`：`now = 2026-11-30T16:30Z`（台灣 12/1 00:30）→ 月初是 `2026-11-30T16:00`；上個月的列不算。
  - `test_llm_refuses_when_over_budget`：花費已達上限時，`call_haiku` 丟 `MonthlyBudgetExceeded`，假 client 沒被呼叫，動態紀錄多一筆 step `budget_stop`、有 error。
  - `test_llm_allows_under_budget`：差 0.01 時照常呼叫。
  - `test_limit_from_app_settings_over_config`：`app_settings` 存 5.0 時上限是 5.0；沒有列時是 config 的 10.0。
  - `test_save_sets_schedule_since_only_on_enable_or_time_change`：只改 limits 時 `schedule_since` 不變；enabled false→true 或 hour 改變時等於 now。
  - `test_effective_topics_defaults_and_overrides`：P1 預設開、P2 預設關；`topic_enabled={"P2-x": True, "P1-y": False}` 生效。
  - `test_english_and_newsletter_over_monthly_budget_429`：英文版和電子報在每月上限到了時回 429 類錯誤，沒有呼叫假 client。
  - `test_migrate_adds_s23_tables`：舊結構資料庫 `check_schema` 拒絕，migrate 後通過（照 `tests/test_newsletter.py` 的 migrate 測試）。
  - `test_schedule_config_loads` 與 `test_bad_schedule_config_names_key`（weekday=7 時訊息含檔名和鍵名）。
- [ ] **Step 2：跑測試確認失敗**
- [ ] **Step 3：實作**。`llm._call` 在建 client 之前檢查；engine 為 None 時用 `get_engine()`。`budget_stop` 的動態紀錄寫 reason（花了多少、上限多少），不寫 tokens。
- [ ] **Step 4：跑測試確認通過**，再跑全部 pytest。
- [ ] **Step 5：Commit** — `feat(s23): app settings table and monthly AI budget`

### Task R1：擷取重試規則、DNS rebinding、PDF 記憶體上限

**Files:**
- Modify: `src/mir/extract.py`, `src/mir/db.py`（`Report.extract_retries`、`extract_gave_up`）, `config/extract.toml`（`pdf_max_memory_mb = 1024`）, `src/mir/settings.py`（ExtractSettings 加欄位）
- Test: `tests/test_extract_retry.py`（新），`tests/test_extract.py` 補案例

**Interfaces:** Produces `is_retryable(reason) -> bool`；`run_extract(..., retry_failed=True, max_retries: int = 3)`；`PoliteFetcher` 用的 transport 在連線時固定 IP。

規則：
- `select_reports(retry_failed=True)` 只多選 `extract_status == failed`、`is_retryable(extract_error)`、`coalesce(extract_retries, 0) < max_retries`、`extract_gave_up` 不是真的報告。
- 重試的那篇 `extract_retries += 1`。重試後仍失敗且 `extract_retries >= max_retries` → `extract_gave_up = True`，`extract_error` 後面加「（永久失敗：已重試 3 次）」，動態紀錄記原因。
- 重試成功：照一般成功處理（`extract_gave_up` 不動）。
- DNS rebinding：自訂 httpcore 網路層（例如繼承 `httpcore.SyncBackend` 改 `connect_tcp`），用 `PoliteFetcher.resolver` 解析、全部位址都要是公開 IP，直接連到檢查過的那個 IP；TLS SNI 和 Host 用原本的主機名稱。實際連線的 IP 不是公開位址就丟 `UnsafeAddress`。`check_address` 保留（早一點擋）。
- PDF：`_pdf_worker` 開頭，`os.name == "posix"` 時 `resource.setrlimit(resource.RLIMIT_AS, (n, n))`，n = `pdf_max_memory_mb * 1024 * 1024`；記憶體不夠時當 `EXTRACT_FAILED`「PDF 超過記憶體上限」。

- [ ] **Step 1：寫會失敗的測試**
  - `test_is_retryable`：`"timeout after 20s"`、`"network error: ConnectError: x"`、`"HTTP 503"` 為真；`"HTTP 404"`、`"HTTP 403 (site refused access)"`、`"robots.txt disallows /"`、`"unsupported content type: x"`、`"PDF: bad"`、None 為假。
  - `test_retry_selects_only_retryable_under_limit`：五篇失敗（逾時 0 次、逾時 3 次、404、5xx gave_up、網路錯誤 2 次）→ 只選第 1、5 篇。
  - `test_third_retry_failure_marks_gave_up`：`extract_retries=2` 的逾時再失敗 → `extract_retries == 3`、`extract_gave_up`、錯誤訊息含「永久失敗」。
  - `test_retry_success_clears_error`。
  - `test_rebinding_never_connects_to_internal_ip`：resolver 第一次回 `93.184.216.34`、第二次起回 `127.0.0.1`；本機開一個 HTTP 伺服器（127.0.0.1 隨機埠）記錄有沒有被連；`extract_url` 結果是 blocked，伺服器收到 0 個請求。
  - `test_pinned_connection_keeps_host_header`：resolver 回公開 IP 但測試把連線導到本機伺服器（假 backend 記錄 connect 的 host），請求的 `Host` 標頭是原本的主機名稱。
  - `test_pdf_memory_limit_set_on_posix`：monkeypatch `os.name` 和假 `resource` 模組，確認用 1024 MB 呼叫 `setrlimit`；Windows 不呼叫。
- [ ] **Step 2：跑測試確認失敗**
- [ ] **Step 3：實作**
- [ ] **Step 4：跑測試確認通過**，再跑全部 pytest。
- [ ] **Step 5：Commit** — `feat(s23): retry rules, pinned DNS, PDF memory limit`

### Task P1：排程器與排程執行（依賴 K1、S1、R1）

**Files:**
- Create: `src/mir/scheduler.py`, `src/mir/scheduled_run.py`, `tests/test_scheduler.py`
- Modify: `src/mir/__main__.py`（`scheduled-run` 指令）, `src/mir/api/config.py`（`MIR_SCHEDULER`，預設 false）, `src/mir/api/app.py`（啟動時 `reap_stale`；`MIR_SCHEDULER=true` 才開 `SchedulerLoop`；關閉時 stop）

**Interfaces:** Consumes K1 `load_pipeline_keywords`、S1 `load_run_settings`/`effective_topics`/`budget_status`、R1 `run_extract(retry_failed=True, max_retries=)`；Produces 共用介面的 scheduler 部分。

`scheduled-run --row N` 做的事：
1. 讀 row；不是 running 就結束（回 2）。
2. 讀設定、關鍵字、`effective_topics`；沒有主題 → status error「沒有啟用的主題」。
3. `run_pipeline([t.id ...], all_pending=True, max_cost=max_cost_usd_per_run, max_searches=max_searches_per_run, run_id=新的, echo=print)`，row 的 run_id 先寫入。
4. `run_extract(retry_failed=True, max_retries=…, run_id=同一個)`。
5. row：`finished_at`、status（pipeline 或重試有錯 → error，否則 ok）、message（新報告數、花費、失敗數）；動態紀錄 `scheduled_run_end`。
6. 任何例外都記到 row 和動態紀錄後再丟出（不靜默）。

子程序：`[sys.executable, "-m", "mir", "scheduled-run", "--row", str(id)]`，`cwd=PROJECT_ROOT`，環境加 `DATABASE_URL=sqlite:///<db_path>`、`PYTHONPATH=src`（沿用現有）；stdout/stderr 附加到資料庫同資料夾的 `scheduled_runs.log`。

- [ ] **Step 1：寫會失敗的測試**
  - `test_latest_slot_weekly_taiwan`：週一 03:00 台灣；`now = 2026-12-07T19:30Z`（台灣週二 03:30）→ slot `2026-12-06T19:00`（台灣週一 03:00）。
  - `test_due_only_once_per_slot`：同一個 slot 已有 row → None。
  - `test_slot_before_schedule_change_is_not_due`：`schedule_since` 在 slot 之後 → None；下週的 slot 到了 → 有。
  - `test_catch_up_only_latest_slot`：睡了三週後醒來只回最近一個 slot。
  - `test_start_run_refuses_when_running`：已有 running → `RunBusy`，spawn 沒被呼叫。
  - `test_reap_marks_dead_pid_interrupted`：running 列 pid 不在 → interrupted、finished_at 有值；pid 還在的不動。
  - `test_tick_starts_run_when_due`：假 spawn，`SchedulerLoop.tick(now)` 到時間時寫一筆 schedule 列，再 tick 一次不重複。
  - `test_scheduled_run_uses_enabled_topics_and_limits`：monkeypatch `run_pipeline`、`run_extract` 記錄參數：主題 = 啟用的、`all_pending=True`、max_cost／max_searches 是設定值、重試有跑；row 變 ok。
  - `test_scheduled_run_error_recorded`：`run_pipeline` 丟例外 → row error、message 有例外類別、動態紀錄有 error。
  - `test_scheduler_not_started_by_default`：`create_app` 沒設 `MIR_SCHEDULER` 時沒有執行緒；設 true 時有。
- [ ] **Step 2：跑測試確認失敗**
- [ ] **Step 3：實作**
- [ ] **Step 4：跑測試確認通過**，再跑全部 pytest。
- [ ] **Step 5：Commit** — `feat(s23): weekly scheduler and scheduled-run command`

### Task A1：設定 API（依賴 P1）

**Files:**
- Create: `src/mir/api/routes_settings.py`, `tests/test_settings_api.py`
- Modify: `src/mir/api/app.py`（註冊）, `tests/test_api.py`（`WRITE_ROUTES` 加兩個 PUT）

**Interfaces:** 照上面「GET /api/settings 回傳」與兩個 PUT 的規格。`next_run_at`：排程開啟時下一個時間點（ISO，`Z`），關閉時 null。`topics` 從 `load_pipeline_keywords()` 來，讀不到時 `topics: []`、`topics_error` 寫原因（不讓整頁壞掉），`name_zh` 用 `topic_zh`。`has_search_key`、`has_ai_key` 只回布林值。寫入的動態紀錄：`settings_update`（reason 列出改了哪些欄位）、`run_now`。

- [ ] **Step 1：寫會失敗的測試**（照 `tests/test_newsletter_api.py` 的 client 寫法）
  - `test_get_requires_login`（401）、`test_get_settings_defaults`（沒有列時回 config 預設，topics P1 開）。
  - `test_put_settings_round_trip`：改 hour、budget、一個主題，GET 拿到新值，`updated_at` 變了，動態紀錄有 `settings_update`。
  - `test_put_settings_stale_updated_at_409`。
  - `test_put_settings_validation_422`：weekday 7、max_searches 0、未知主題 ID。
  - `test_put_requires_same_origin_and_json`（403、415）。
  - `test_run_now_501_without_scheduler`、`test_run_now_501_without_tavily_key`、`test_run_now_429_over_budget`、`test_run_now_409_when_running`、`test_run_now_202_spawns`（假 spawn，回 run，`running` 變 true）。
  - `test_budget_in_get`：花費列造成 exceeded 時 `budget.exceeded == true`。
- [ ] **Step 2：跑測試確認失敗**
- [ ] **Step 3：實作**（spawn 從 `app.state.spawn` 拿，測試可換掉）
- [ ] **Step 4：跑測試確認通過**，再跑全部 pytest。
- [ ] **Step 5：Commit** — `feat(s23): settings API`

### Task F1：設定頁與花費紅字（JSON 已定，可和 P1 同時做）

**Files:**
- Create: `web/src/pages/SettingsPage.tsx`, `web/src/pages/SettingsPage.test.tsx`
- Modify: `web/src/nav.ts`（設定 open: true）, `web/src/App.tsx`（`/settings`）, `web/src/lib/types.ts`, `web/src/pages/ActivityPage.tsx`（上方紅字）, `web/src/components/Sidebar.test.tsx`（「設定」不再是尚未開放）

畫面（由上到下）：
1. 紅字區（`role="alert"`）：`budget.exceeded` 時「本月 AI 花費 US$x 已達上限 US$y，系統已停止呼叫 AI」；`topics_error`；`scheduler_active == false` 時灰字「這台伺服器沒有開啟排程功能（本機開發正常）」。
2. 排程：開關、星期幾下拉（一到日）、時間（時、分）；顯示「下次執行：…（台灣時間）」。
3. 上限：每月 AI 花費（顯示本月已花）、每次 Tavily 搜尋次數、每次 AI 花費。
4. 主題：依 P1、P2、P3 分組勾選，每組「全選／全不選」；顯示啟用數。
5. 「儲存設定」按鈕：存檔中停用，30 秒逾時；409 顯示「設定已在別處被修改，請重新整理」；成功顯示「已儲存」。有沒存的修改時離開頁面要提醒（`beforeunload`，照電子報頁）。
6. 「立即執行一次」：按了先在頁面上確認（不用 `window.confirm`）：「會使用 Tavily 額度並花 AI 費用（每次上限 US$x）」；錯誤碼顯示後端訊息。
7. 最近執行：表格（開始、結束、方式、狀態、訊息），顯示 run_id 文字。

ActivityPage：載入時呼叫 GET `/api/settings`，`budget.exceeded` 時頁面上方紅字同一句；這個請求失敗只 `console.error`，不擋頁面。

- [ ] **Step 1：寫會失敗的 Vitest**（用 `fakeFetch.ts`）：載入顯示預設值；改時間和主題後存檔送出的 body 正確；409 訊息；exceeded 紅字（設定頁和即時動態頁）；立即執行要先確認，確認後送 PUT；501 訊息顯示；勾選框反映伺服器值。
- [ ] **Step 2：確認失敗** — `cd web; npm test`
- [ ] **Step 3：實作**
- [ ] **Step 4：`npm test`、`npm run build` 全部通過**
- [ ] **Step 5：Commit** — `feat(s23): settings page`

### Task E1：e2e 與文件（依賴 A1、F1）

**Files:**
- Modify: `tests/e2e_seed.py`（產生 `keywords.json`：兩個 P1、一個 P2 的假主題，回傳路徑）, `web/playwright.config.ts`（後端 env `MIR_KEYWORDS`、`TAVILY_API_KEY: ""`、`MIR_SCHEDULER` 不設）, `docs/planning/deploy_agent37.md`, `CLAUDE.md`, `docs/memory/DECISIONS.md`, `docs/memory/STATUS.md`, `docs/planning/ROADMAP.md`
- Create: `web/e2e/settings.spec.ts`

- [ ] **Step 1：寫 e2e**（Chromium、WebKit）：開 `/settings` 看到三個假主題；改時間與勾一個 P2，儲存，重新整理還在；「立即執行一次」確認後顯示 501 訊息；即時動態頁沒有紅字。
- [ ] **Step 2：文件**
  - `deploy_agent37.md`：新增一節「s23 開啟排程（使用者操作）」：更新程式（第 11 節，migrate 會建兩個表）→ `.env` 設 `MIR_KEYWORDS`、`MIR_SCHEDULER=true` → `set_server_ai_key.py --name TAVILY_API_KEY` → 重新啟動 → 設定頁打開排程 → cron-job.org 設定（每週一 03:00 台灣時間打 `https://…/api/health`；建議 03:00–05:00 每 10 分鐘一次，避免跑到一半睡著）→ 第一次用「立即執行一次」、主題只開 1 個、搜尋上限 5 次實測（會花錢，先問）。把「s23 決定」的地方改成這次的決定。
  - Windows 本機怎麼測（PROMPTS s23 要求）：資料庫複本、`MIR_SCHEDULER=true`、主題只開 1 個、搜尋上限 3、按「立即執行一次」或把排程時間設成 2 分鐘後；會花少量 Tavily 額度與 AI 費用。
  - CLAUDE.md：資料夾結構加新檔與 `config/schedule.toml`；常用指令加 `python -m mir scheduled-run`；程式慣例加每月上限與排程兩行。
  - DECISIONS：使用者 5 個決定；C1–C14 標「Claude 建議，待使用者確認」。
- [ ] **Step 3：依序跑全部**：`pytest -q` → `npm test` → `npm run build` → `npm run e2e`，全部通過。
- [ ] **Step 4：Commit** — `test(s23): settings e2e; docs`

---

## 執行方式（照 CLAUDE.md 第 9 條）

- 經理是 Claude，只分配、審查、merge（本機 main，不 push）。worker 用 Sonnet，各自 worktree，一件事一個，同時最多 3 個。
- 順序：
  1. K1、S1、R1 同時做（3 個 worker）。S1 和 R1 都改 `db.py`，merge 時經理處理衝突。
  2. P1（等 K1、S1、R1 merge）；F1 同時開始（JSON 已定）。
  3. A1。
  4. E1。
- 每個 task 做完開一次唯讀 reviewer，沒有 high／medium 才 merge；進度寫在 `docs/planning/ROADMAP.md`。
- 花費：全部用假 client、假 Tavily、假 spawn，不花錢。

## 驗證

1. 自動測試：pytest、Vitest、build、e2e 依序全過；`WRITE_ROUTES` 測試過；`verify_deploy_bundle.py --browser`（假資料，不連外）通過且包內有 `data/keywords.json`；commit 前掃描 `.env`、`*.db`、`sk-ant-`、`tvly-`。
2. 使用者醒來後確認：C1–C14 的建議。
3. 之後要先問使用者才做：本機用 1 個主題實測一次（少量 Tavily、約 US$0.05）；部署到 Agent37；放 Tavily key；設定 cron-job.org；伺服器上實測。

---

## 完成紀錄（2026-12-04）

程式全部做完，全程用假 client、假 Tavily、假 spawn：沒有呼叫 Claude 或 Tavily、沒有連 Agent37、沒有 push。

### 做了什麼

| 任務 | 內容 | merge |
|---|---|---|
| K1 | 關鍵字 JSON（`keywords.json`，不含備註與停用主題）、`load_pipeline_keywords()`、打包時產生並檢查、`set_server_ai_key.py --name TAVILY_API_KEY`、`.env.server.example` 加 `MIR_KEYWORDS`、`MIR_SCHEDULER` | `56eb3ca` |
| S1 | `app_settings`、`scheduled_runs` 表、`config/schedule.toml`、每月 AI 花費上限（`budget.py`，`llm.py` 每次呼叫前檢查；英文版與電子報回 429） | `4f2cd7f` |
| R1 | 擷取重試規則（只重試逾時、連線錯誤、5xx，最多 3 次）、連線時固定 IP（DNS rebinding）、PDF 子程序記憶體上限 | `ddb828f` |
| P1 | 排程器（`scheduler.py` 背景執行緒、時間點計算、啟動時清掉中斷的、跳過的時間點作廢）、`python -m mir scheduled-run` | `6580689` |
| F1 | 設定頁（排程、上限、主題、立即執行一次、最近執行）、超過上限的紅字（設定頁與即時動態頁） | `5f3f250` |
| A1 | `GET /api/settings`、`PUT /api/settings`（`updated_at` 過期回 409）、`PUT /api/settings/run-now` | `26f0d4e` |
| E1 | 設定頁端到端測試（Chromium、WebKit）、e2e 用的假 `keywords.json`、部署文件第 15 節、CLAUDE.md、DECISIONS、ROADMAP；修 A1 審查剩下的 2 個 low：損壞設定的訊息改成「設定資料損壞，請聯絡維護人員（重新儲存設定可取代）」，`settings_damaged` 動態紀錄只在訊息和上次不同時才記（不是每次 GET 都記） | 本次 commit |

E1 的 e2e 設定：後端用 `MIR_KEYWORDS` 指到暫存的假關鍵字檔（三個主題：兩個 P1、一個 P2）、`TAVILY_API_KEY` 與 `ANTHROPIC_API_KEY` 設成空字串、`MIR_SCHEDULER=false`，所以「立即執行一次」一定停用、API 回 501，永遠不會開始真的蒐集。測試完會把設定頁存過的值還原。

### 測試結果（main 加 E1，一個跑完再跑下一個）

- pytest：1932 passed、1 skipped
- Vitest：407 passed
- build：通過
- e2e：41 passed、1 skipped（Chromium、WebKit 各跑一次設定頁的 5 個測試）

### 還沒做（要先問使用者）

1. 使用者確認 C1–C14 與經理選擇（`docs/memory/DECISIONS.md` 2026-12-04 的「待使用者確認」各行）。
2. 本機用 1 個主題實測一次（少量 Tavily、約 US$0.05；步驟在 `deploy_agent37.md` 15.10）。
3. 部署到 Agent37（15.1 到 15.4）、放 Tavily key（15.3）、設定 cron-job.org（15.5）、在伺服器上用小設定實測（15.7）。
4. 未知：Agent37 沙盒睡著時，已經在跑的蒐集程序是被暫停還是被殺掉；第一次蒐集時看設定頁「最近執行」有沒有「已中斷」（部署時確認）。
5. 沒有做：`verify_deploy_bundle.py --browser` 這次沒有重跑（打包與驗證的測試在 pytest 裡通過，K1 時已確認包內有 `data/keywords.json`）；部署前要再跑一次。
