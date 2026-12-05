# UI 深色改版 實作計畫

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 全站改成 CLAUDE.md「UI 設計規範」的深色樣式，挑選頁表格改卡片（上下兩段），新增「待挑選／本週新增」數字列。

**Architecture:** 先在 `web/src/index.css` 的 `@theme` 定義主題色與標題字體，再把常用的 class 組合集中在 `web/src/lib/ui.ts`，各元件改用它們（不再寫 slate、red、sky 等色號）。數字列只用現有清單 API 讀 `total`，不改後端；後端只改一處：字體檔要長期快取。

**Tech Stack:** React 19、TypeScript、Tailwind CSS 4（`@theme`）、Vitest、Playwright；新套件只有 `@fontsource/noto-sans-tc`；後端 FastAPI（只動 `routes_web.py`）。

**Spec:** `docs/superpowers/specs/2026-12-05-ui-dark-redesign-design.md`（第二輪樣張的選擇已寫進第 5、6、7.2 節）；驗收例子：`docs/features/ui_curate.feature`。

## 時間、花費、分工

- 花費：0。不呼叫 Claude API、不用 Tavily、不連 Agent37。部署另外問使用者。
- 估時（工作量，照設計文件第 10 節）：約 3–3.5 天；worker 平行做，實際等待時間會短一些。
- 分工（CLAUDE.md 硬性規則 9）：
  - Claude 當經理，只分配、審查、merge。
  - worker 一律 Sonnet，各自一個 worktree，同時最多 3 個。
  - 每個檢查點開一個唯讀 reviewer，審過才 merge 進 `feat/ui-dark`（經理 worktree `.claude/worktrees/mgr-ui`）。
  - 全部完成再 merge 進 `main`。
  - 進度寫在 `docs/planning/ROADMAP.md`。

| 順序 | 任務 | 誰 | 同時進行 |
|---|---|---|---|
| 0 | 使用者確認 `ui_curate.feature` | 使用者 | — |
| 1 | 主題色、字體、共用 class | worker A | — |
| 2 | 共用元件（上方列、側欄、按鈕、提示、標籤） | worker A | — |
| 3 | 各頁換色（分兩半） | worker A、worker B | 和 4a、5 同時 |
| 4a | 數字列與卡片的測試（QA，寫完應全部失敗，經理鎖住） | worker C | 和 3 同時 |
| 4b | 數字列與卡片的程式（RD，最多 5 輪） | worker C | 3 merge 後 |
| 5 | s20 前端 6 個 low、上傳報告「對照省略」用字 | worker B（做完 3b 後） | — |
| 6 | 依序跑全部測試、量大小、對比紀錄、文件、使用者目視驗收 | 經理 | — |

檢查點（各開 reviewer）：
- 任務 2 後。
- 任務 3 後。
- 任務 4b 後：另加 security-reviewer，看字體檔路由的改動。
- 任務 5 後。

## Global Constraints

- 顏色只能用主題色；元件裡不准再出現 `slate-`、`red-`、`orange-`、`amber-`、`sky-`、`emerald-`、`green-`、`blue-`、`bg-white`、`text-black`（任務 6 用 grep 檢查為 0）。
- 不改任何文字內容、API 行為（數字列是唯一的新功能；「對照省略」用字是 s20 留下的修正）。
- 測試只能改寫，不能刪；檢查色號的斷言改成檢查主題色 class（例如 `text-danger`）。
- 測試一次只跑一種：pytest、Vitest、e2e 不同時跑。
- 不准 `dangerouslySetInnerHTML`；不連 Google Fonts；CSP 不放寬。
- 不要：純黑底、高飽和色、毛玻璃、大陰影、膠囊形按鈕、中文負字距、側欄左側色條、外框標籤、表情符號。
- `transition` 寫明屬性（`transition-[background-color,transform]`），不寫 `transition-all`；按下縮放只在 `motion-safe:`。
- 套件：`npm install --save-exact`，commit `package-lock.json`，`npm audit` 高風險 0。
- commit 前檢查（CLAUDE.md）照常：沒有 `.env`、`data/`、`*.db`、`output/`；grep `sk-ant-`、`tvly-` 為 0。

## Review Focus

1. 很長、沒有空格的英文標題或網域在 375px 寬時撐破卡片 → 要換行（`break-words`／`min-w-0`）。測試：任務 4a 的 UC-12 e2e。
2. 測試機或 client 的時區不是台灣時，「本週一」算錯 → 一律用 `Asia/Taipei` 算。測試：任務 4a 的 UC-05（固定時間，不依賴機器時區）。
3. 淡化的卡片（不符合篩選）文字對比低於 4.5:1 → 淡化 60% 時次要文字只有 3.6:1，改成 75%（4.9:1）。測試：任務 1 的對比測試加「75% 淡化」組合；任務 4a 的 UC-10 斷言 `opacity-75`。
4. 字體檔每次開頁都重新下載（目前 `.woff2` 回 `no-store`）→ 字體檔名有 hash，加進長期快取。測試：任務 1 的 pytest。
5. 數字列的查詢失敗或很慢時顯示 0 或卡住清單 → 顯示「—」、console.error，清單照常。測試：任務 4a 的 UC-06。

---

### Task 0：使用者確認驗收例子

- [ ] **Step 1：** 經理把 `docs/features/ui_curate.feature` 給使用者看，特別確認兩個「Claude 提議」：UC-07（存檔後數字更新）、UC-10（淡化 60% 改 75%）。
- [ ] **Step 2：** 依使用者回覆改 `.feature`，commit：`docs(ui): curate count row and card scenarios`。

### Task 1：主題色、字體、共用 class

**Files:**
- Modify: `web/src/index.css`、`web/src/main.tsx`、`web/package.json`、`web/package-lock.json`
- Create: `web/src/lib/ui.ts`、`web/src/lib/contrast.ts`
- Test: `web/src/lib/theme.test.ts`（新）、`tests/test_web_routes.py`（加測試）
- Modify: `src/mir/api/routes_web.py`（`LONG_CACHED`）

**Interfaces:**
- Produces（Tailwind 主題色，`@theme` 裡的 `--color-*`；後面所有任務只用這些名稱）：
  `canvas #1C1C1B`、`surface #232322`、`fg #EEEDE9`、`fg-sub #B5B4AE`、`line rgb(255 255 255 / .07)`、`line-strong rgb(255 255 255 / .16)`、`chip rgb(255 255 255 / .06)`、`sage #A9B59B`、`sand #C8B48E`、`danger #E3B4AE`、`danger-base #C2908A`、`warn #E2C99A`、`warn-base #C8A86E`、`focus rgb(238 237 233 / .7)`；字體 `--font-title: "Noto Sans TC", var(--font-sans)`（class `font-title`）。
- Produces（`web/src/lib/ui.ts`，字串常數）：
  - `BTN`：中性按鈕。`border-line-strong`、`text-fg`、hover `bg-white/5`、`motion-safe:active:scale-[.97]`、`focus-visible:ring-focus`、圓角 6。
  - `BTN_STRONG`：`BTN` 加 `font-semibold`。
  - `SEG_ON`：分段按鈕選中，`bg-fg text-canvas`。
  - `INPUT`：`bg-surface border-line-strong text-fg`。
  - `CARD`：`rounded-xl border border-line bg-surface px-5 py-[18px]`。
  - `ALERT_DANGER`：`rounded-lg bg-danger-base/20 px-3 py-2.5 text-sm text-danger`。
  - `ALERT_WARN`：同上，換成 `bg-warn-base/18 text-warn`。
  - `CHIP`：`bg-chip text-fg`。
  - `CHIP_DANGER`：`bg-danger-base/16 text-danger`。
  - `CHIP_WARN`：`bg-warn-base/16 text-warn`。
  - `CHIP_HIGH`：`bg-sage/14 text-sage`。
  - `CHIP_MID`：`bg-sand/14 text-sand`。
  - `LINK`：`text-fg underline underline-offset-3`。
  - `PAGE_TITLE`：`font-title text-[22px] font-semibold`。
  - `FADED`：`opacity-75`。
- Produces（`web/src/lib/contrast.ts`）：`contrastRatio(fg: string, bg: string): number`（`#RRGGBB`）、`blend(fg: string, bg: string, alpha: number): string`。

- [ ] **Step 1：寫失敗的測試 `web/src/lib/theme.test.ts`**
  - 用 `import css from "../index.css?raw"` 讀出 `--color-*` 值，斷言上面每個名稱都存在且值相同。
  - 對比都要 ≥ 4.5：
    - `fg`、`fg-sub`、`danger`、`warn`、`sage`、`sand` 各在 `canvas`、`surface` 上。
    - `danger` 在 `blend(danger-base, canvas, .20)` 上。
    - `warn` 在 `blend(warn-base, canvas, .18)` 上。
    - 淡化 75%：`blend(fg-sub, canvas, .75)` 在 `blend(surface, canvas, .75)` 上；同樣檢查 `danger`、`warn`。
  - 斷言 `index.css` 有 `color-scheme: dark`、`prefers-reduced-motion`。
- [ ] **Step 2：寫失敗的 pytest**：`tests/test_web_routes.py::test_font_assets_long_cached`：dist 的 assets 放一個 `x-abc123.woff2`，GET 回 200、`content-type: font/woff2`、`cache-control` 等於 `LONG_CACHE`。
- [ ] **Step 3：跑兩個測試確認失敗**（先 Vitest：`cd web; npx vitest run src/lib/theme.test.ts`；再 pytest：`.\.venv\Scripts\python.exe -m pytest -q tests/test_web_routes.py`）。
- [ ] **Step 4：實作**
  - `index.css`：
    - `@theme` 加主題色與 `--font-title`。
    - `html` 設 `color-scheme: dark`、`background: var(--color-canvas)`、`color: var(--color-fg)`。
    - 細捲軸：6px、`rgba(255,255,255,.12)`。
    - `@media (prefers-reduced-motion: reduce)` 關掉 transition 與 transform。
    - 數字等寬用 Tailwind `tabular-nums`。
  - `npm install --save-exact @fontsource/noto-sans-tc`，`main.tsx` 只 import `500.css`、`600.css`；`npm audit` 高風險 0。
  - `routes_web.py`：`LONG_CACHED = (".js", ".css", ".woff", ".woff2")`。
  - `ui.ts`、`contrast.ts` 照 Interfaces。
- [ ] **Step 5：依序跑** Vitest（theme.test）→ pytest（test_web_routes.py）→ `npm run build`，全過；記下 `web/dist/assets` 裡字體檔的數量與總大小。
- [ ] **Step 6：Commit** `feat(ui): dark theme tokens, title font, shared classes`

### Task 2：共用元件

**Files:** Modify `web/src/components/{Layout,Sidebar,StateViews,Pager,Badges,BudgetBanner,RequireAuth,Highlight,ManualMark}.tsx`、`web/src/lib/notices.tsx`；Test：對應的 `*.test.tsx`。

**Interfaces:**
- Consumes：Task 1 的 `ui.ts`。
- Produces：
  - `Badges` 的色調對照：`red` 用 `CHIP_DANGER`，`orange` 用 `CHIP_WARN`，`gray`、`blue`、`green` 都用 `CHIP`。`lib/badges.ts` 的 `tone` 值不改。
  - `RelevanceTag`：`高` 用 `CHIP_HIGH`，`中` 用 `CHIP_MID`，其他用 `CHIP`。顯示文字不改。

- [ ] **Step 1：改寫測試**
  - `Sidebar.test.tsx`：目前頁面有 `bg-surface`、沒有左側邊框。
  - 新增 `Badges.test.tsx`（UC-13）：
    - `需人工確認` 有 `text-danger`。
    - `僅依搜尋摘要` 有 `text-warn`。
    - `待摘要`、`可用於電子報` 有 `bg-chip`。
    - `RelevanceTag` 的 `高` 有 `text-sage`、`中` 有 `text-sand`。
  - `BudgetBanner`：有 `text-danger`。
  - `notices.test.tsx`：現有的 sticky、mb-3 斷言保留；存檔失敗提示加斷言 `text-danger`。
- [ ] **Step 2：跑 Vitest 確認新斷言失敗。**
- [ ] **Step 3：實作**
  - 上方列與側欄：底色 `bg-canvas`，分隔線 `border-line`。
  - 側欄：目前頁面 `bg-surface text-fg`，其他 `text-fg-sub`。
  - 「尚未開放」標籤用 `CHIP`。
  - 頁面標題用 `PAGE_TITLE`。
  - 提示用 `ALERT_DANGER`、`ALERT_WARN`。
  - 按鈕用 `BTN`。
- [ ] **Step 4：`cd web; npm test` 全過。**
- [ ] **Step 5：Commit** `feat(ui): dark shared layout, badges, notices`
- [ ] **檢查點：** reviewer（唯讀）看任務 1–2 的 diff：主題色只在 `index.css` 定義一次、沒有違反「不要」清單、對比測試存在。過了才 merge 進 `feat/ui-dark`。

### Task 3：各頁換色（兩個 worker 平行）

**3a（worker A）Files:** `web/src/pages/{LoginPage,ActivityPage,SettingsPage,UploadPage,NotFoundPage,NotOpenPage}.tsx` 與其測試。
**3b（worker B）Files:** `web/src/pages/{ReportDetailPage,NewsletterPage}.tsx`、`web/src/components/{CurationPanel,CurationControls,ReportFilterBar,ExportButton,NewsletterPreview}.tsx` 與其測試、`web/e2e/evidence.spec.ts`。
（`CuratePage.tsx` 留給任務 4，兩人都不碰。）

**Interfaces:** Consumes `ui.ts`。

- [ ] **Step 1：改寫檢查色號的斷言**（只改寫、不刪）：
  - `ActivityPage.test.tsx:55`：`bg-red-50` 改成錯誤列有 `bg-danger-base/10`、錯誤文字有 `text-danger`。
  - `CurationControls.test.tsx:251`：`text-red-900` 改成 `text-danger`。
  - `CurationControls.test.tsx:300`：`text-orange-900` 改成 `text-warn`。
  - `ExportButton.test.tsx:98`：`text-orange-700` 改成 `text-warn`。
  - `ExportButton.test.tsx:120`：`text-red-700` 改成 `text-danger`。
  - `ReportDetailPage.test.tsx:78-83`、`e2e/evidence.spec.ts:32,47`：`text-slate-500` 改成 `text-fg-sub`，`text-red-700` 改成 `text-danger`。
  - 新增：`CurationControls` 選中的決定按鈕有 `bg-fg`（`SEG_ON`）。
- [ ] **Step 2：跑 Vitest 確認這些斷言失敗。**
- [ ] **Step 3：實作**（照設計文件第 6 節）：
  - 主要按鈕（登入、立即執行一次、匯出）用 `BTN_STRONG`，其他用 `BTN`。
  - 輸入框、下拉選單用 `INPUT`。
  - 連結用 `LINK`。
  - 表格：表頭 `text-fg-sub`、列 `border-line`、錯誤列 `bg-danger-base/10` 加 `text-danger`、「成功」不上色。
  - 設定頁各區塊用 `CARD`。
  - 詳細頁與電子報預覽內文 `leading-[1.7]`、段落留白；報告標題用 `font-title font-medium`。
- [ ] **Step 4：依序跑** `npm test` → `npm run e2e`，全過。
- [ ] **Step 5：Commit**（各自）`feat(ui): dark pages (activity, settings, upload, login)`／`feat(ui): dark pages (detail, newsletter, curation controls)`
- [ ] **檢查點：** reviewer 看 3a、3b：測試只有改寫、沒有刪除（`git diff --stat` 加逐檔看 `-` 行），不違反「不要」清單。過了 merge。

### Task 4a：數字列與卡片的測試（QA worker，先寫、應全部失敗）

**Files:**
- Create: `web/src/lib/week.test.ts`、`web/src/components/CurateCounts.test.tsx`、`web/src/components/CurateCard.test.tsx`、`web/e2e/ui-curate.spec.ts`、`web/src/test/uiCurateScenarios.test.ts`
- Modify: `web/src/pages/CuratePage.test.tsx`、`CuratePage.fix.test.tsx`、`web/e2e/curate.spec.ts`（只改寫表格相關的斷言）、`tests/e2e_seed.py`（加 UC-12 的長標題報告、讓 UC-01 的數字固定）

**Interfaces（測試照這些名稱寫，4b 照這些名稱實作）：**
- `web/src/lib/week.ts`：`taipeiMonday(now: Date): string`，回 `YYYY-MM-DD`。
- `web/src/lib/curateCounts.ts`：
  - `type CountKind = "undecided" | "thisWeek"`。
  - `countFilters(kind: CountKind, now: Date): CurateFilters`：從 `DEFAULT_CURATE_FILTERS` 出發。`undecided` 設 `decision: "undecided"`；`thisWeek` 設 `dateField: "found"`、`from: taipeiMonday(now)`。
  - `countApiQuery(kind: CountKind, now: Date): string`：`toCurateApiQuery(countFilters(...))`，再把 `page_size` 換成 `1`。
- `web/src/components/CurateCounts.tsx`：
  - `CurateCounts({ refreshKey, onPick }: { refreshKey: number; onPick: (kind: CountKind) => void })`。
  - 兩個 `<button>`，`data-testid` 分別是 `"count-undecided"`、`"count-this-week"`。
  - 載入失敗時顯示「—」。
- `web/src/components/CurateCard.tsx`：
  - `CurateCard` 的 props 和現在的 `CurateRow` 一樣。
  - 根元素是 `<article data-testid="curate-row">`；讀者區 `data-testid="reader-scores"`。
  - 不符合篩選時，根元素有 `FADED`（`opacity-75`）與 `data-off-filter="true"`。
  - `ReaderScores` 一起搬進這個檔；主要讀者 `font-semibold text-fg`。

- [ ] **Step 1：寫測試**（名稱帶 UC 編號）：
  - `week.test.ts`（UC-05）：
    - `taipeiMonday(new Date("2026-12-06T15:59:00Z")) === "2026-11-30"`。
    - `taipeiMonday(new Date("2026-12-06T16:00:00Z")) === "2026-12-07"`。
    - 星期三中午回當週一。
  - `CurateCounts.test.tsx`（假 fetch）：
    - UC-01：顯示「待挑選 14」「本週新增 21」，數字元素有 `font-semibold`，沒有 `text-sage`、`text-sand`。
    - UC-02：請求網址不含 `topic=`，有 `page_size=1`，有 `relevance=高`、`relevance=中`。
    - UC-06：fetch 失敗時兩處都是「—」、沒有「0」、`console.error` 被呼叫。
    - UC-07：`refreshKey` 變了會重抓。
  - `CuratePage.test.tsx`：
    - UC-03：有主題篩選時點「待挑選」，網址變成 `decision=undecided` 而且沒有 `topic`。
    - UC-04：點「本週新增」，網址有 `date_field=found` 與 `from=<本週一>`。
    - UC-07：存檔成功後 `CurateCounts` 重抓。
    - UC-08：沒有 `table` 元素。每張卡片有標題連結、日期、來源與主題、摘要、警告（`text-warn`）、標籤、讀者、三個決定按鈕、兩個下拉選單。
    - 現有斷言改寫：
      - `CuratePage.test.tsx:510-535`、`CuratePage.fix.test.tsx:365,558`：`opacity-60` 改成 `opacity-75`。
      - `CuratePage.test.tsx:274-275`：`font-bold` 改成 `font-semibold`。
      - `CuratePage.test.tsx:309`：`text-orange-700` 改成 `text-warn`。
  - `CurateCard.test.tsx`：
    - UC-10：`note` 有值時，根元素有 `opacity-75` 與現有說明文字。
    - UC-13：卡片內的標籤色。
  - `e2e/ui-curate.spec.ts`（Chromium、WebKit）：
    - UC-01、UC-03、UC-04、UC-09、UC-11。
    - UC-12：`page.setViewportSize({width:375,height:800})`；斷言 `document.documentElement.scrollWidth <= clientWidth`；決定按鈕與讀者的 `boundingBox().y` 不同，而且都在畫面內。
  - `e2e/curate.spec.ts:118`：`/opacity-60/` 改成 `/opacity-75/`。
  - `uiCurateScenarios.test.ts`：讀 `docs/features/ui_curate.feature` 的所有 `UC-\d+`，斷言每個編號都出現在某個測試檔的測試名稱裡。
- [ ] **Step 2：依序跑** Vitest → e2e，確認新測試全部失敗（失敗原因是找不到模組或元素，不是語法錯誤）。
- [ ] **Step 3：Commit** `test(ui): curate count row and card scenarios (UC-01..13)`；經理記下這個 commit 當鎖定基準。

### Task 4b：數字列與卡片的程式（RD worker，最多 5 輪）

**Files:** Create `web/src/lib/week.ts`、`web/src/lib/curateCounts.ts`、`web/src/components/CurateCounts.tsx`、`web/src/components/CurateCard.tsx`；Modify `web/src/pages/CuratePage.tsx`。

**Interfaces:** 照任務 4a 的 Interfaces 實作；不准改 4a 的測試檔（reviewer 用 `git diff <基準>` 檢查）。

- [ ] **Step 1：實作 `taipeiMonday`**：用 `Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Taipei", ... })` 取台灣日期與星期，往回推到星期一。
- [ ] **Step 2：實作 `countFilters`、`countApiQuery`。**
- [ ] **Step 3：實作 `CurateCounts`**：
  - 兩個查詢各自用 `apiFetch<CurationPage>`，讀 `total`。
  - 要有逾時，沿用 `QUIET_REFRESH_TIMEOUT_MS`。
  - 失敗時 `console.error("[curate-counts]", ...)`。
  - 樣式：文字 `text-fg-sub`；數字 `font-semibold text-fg tabular-nums`；hover 加底線；沒有外框、沒有底色。
- [ ] **Step 4：實作 `CurateCard`**（版面照設計文件 7.2）：
  - 上段：
    - 第一行：標題（`font-title font-medium`、`min-w-0 break-words`），日期在右邊。
    - 第二行：來源 · 主題。
    - 再來依序是摘要、警告、標籤列。
  - `border-t border-line` 分隔。
  - 下段：讀者在左，`CurationControls compact` 在右，用 `flex flex-wrap justify-between`。
- [ ] **Step 5：改 `CuratePage`**：
  - 標題下放 `CurateCounts`；`onPick` 用 `navigate("?" + toCurateSearchParams(countFilters(kind, new Date())))`。
  - `refreshKey` 在存檔成功（`rowSaved`、`rowLateSaved`）與重新載入時加 1。
  - `CurateTable` 改成卡片清單（`space-y-3`），刪掉 `min-w-[1000px]` 與 `<table>`。
- [ ] **Step 6：依序跑** Vitest → e2e，沒全過就修，最多 5 輪；還沒過就停下交給經理。
- [ ] **Step 7：Commit** `feat(ui): curate cards and count row`
- [ ] **檢查點：** reviewer 加 security-reviewer，確認：
  - 4a 的測試檔沒被改（`git diff <基準> -- <4a 的測試檔>` 為空）。
  - 沒有 `dangerouslySetInnerHTML`。
  - 字體檔快取的改動沒有放寬可下載的副檔名。

  過了才 merge。

### Task 5：s20 前端 low 與「對照省略」用字

**Files:** `web/src/pages/UploadPage.tsx`、`UploadPage.fixes.test.tsx`、`web/src/pages/ReportDetailPage.tsx`、`ReportDetailUpload.test.tsx`、`docs/planning/s20_upload_plan.md`（已知風險那行改成已修）。

- [ ] **Step 1：寫失敗的測試**，每個問題一個（來源：`s20_upload_plan.md` 已知風險「前端 6 個 low」）：
  - 同一個錯誤不重複顯示。
  - 換檔案後舊錯誤清掉。
  - 501／503 不顯示「確認沒送出」。
  - 狀態文字在 `aria-live` 區塊裡。
  - 日期「今天」在台灣時間午夜前後的邊界。
  - 開工前先用 `git log -S` 找出第 6 項，寫進 commit 訊息。
  - 上傳報告的省略對照：有 SharePoint 連結時顯示「對照省略：請看 SharePoint 上的原檔」，沒有時顯示「對照省略：內部購買報告，沒有公開原文」；一般報告仍是「對照省略：請看原文連結」。
- [ ] **Step 2：跑 Vitest 確認失敗。**
- [ ] **Step 3：實作。**
- [ ] **Step 4：依序跑** `npm test` → `npm run e2e`，全過。
- [ ] **Step 5：Commit** `fix(upload-ui): s20 low issues; omitted-quote wording for uploads`
- [ ] **檢查點：** reviewer。過了 merge。

### Task 6：收尾（經理）

- [ ] **Step 1：依序跑全部測試**，一次一種：
  1. `.\.venv\Scripts\python.exe -m pytest -q`
  2. `cd web; npm test`
  3. `npm run build`
  4. `npm run e2e`

  全過才往下。WebKit 不穩定的 e2e 單獨重跑一次，結果照實記錄。
- [ ] **Step 2：grep 檢查**：
  - `web/src` 非測試檔裡沒有 Global Constraints 列出的色號。
  - 沒有 `transition-all`、`dangerouslySetInnerHTML`、`fonts.googleapis`。
- [ ] **Step 3：量大小**：
  - `web/dist/assets` 的總大小、字體檔數量。
  - 用 Playwright 在挑選頁量第一次開頁下載的字體大小。
  - `scripts\verify_deploy_bundle.py --browser` 要先 commit 乾淨。
- [ ] **Step 4：文件**：
  - 設計文件最後加「完成紀錄」：對比表、大小、情境對照表（UC 編號 → 測試名稱）。
  - 更新 `ROADMAP.md`、`STATUS.md`、`DECISIONS.md`。
  - 更新 CLAUDE.md：`ui.ts`、`CurateCard`、`CurateCounts`，並刪掉「還沒實作」。
- [ ] **Step 5：使用者驗收**：使用者在本機（Mac 或 Windows 瀏覽器）看每一頁，確認沒有看不清的字、警告夠醒目。
- [ ] **Step 6：** 問使用者要不要 merge 進 `main`、push、部署 Agent37（部署照 `deploy_agent37.md` 的 `-CodeOnly` 流程；不用 migrate）。
