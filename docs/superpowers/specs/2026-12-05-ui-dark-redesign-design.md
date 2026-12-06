# UI 深色改版設計文件

日期：2026-12-05
狀態：使用者 2026-12-05 確認（第 13 節 5 項全部同意，原話「可以」）。2026-12-05 第二輪樣張（`.superpowers/brainstorm/5136-1796482932/content/dark-round2.html`）使用者選：提示用 B（淡底、沒有框）、卡片用 B（上下兩段）、其他頁預覽全部採用（原話「B,B 第三組全部都要」）；結果已寫進第 5、6、7.2 節。
相關：CLAUDE.md「UI 設計規範」（已定的規範都在那裡，本文件不重抄數值）、`docs/memory/STATUS.md`「UI 深色改版」（討論過程）

## 1. 為什麼做

使用者覺得目前的儀表板太單調。要的感覺（使用者原話）是「低調、克制、不廉價，且自帶獨特氣質與品味」：深色但不是純黑、低飽和、極簡、線條俐落、留白。這是使用者自己的感受，不是為了評審加分。

## 2. 目標、不做的事、失敗條件

目標：
- 全站改成 CLAUDE.md「UI 設計規範」的深色樣式：登入、即時動態、挑選與歸類、報告詳細、電子報、設定、找不到頁面、尚未開放頁面，以及共用的上方列、側欄、提示訊息。
- 挑選頁的報告清單從表格改成卡片。
- 挑選頁標題下新增數字列「待挑選 N　本週新增 N」，點了套用對應篩選。2026-12-06 使用者決定再加「已採用 N」（不限相關度，方便把舊報告改回不採用；UC-14）。
- 頁面標題與報告標題改用思源黑體（Noto Sans TC）。

不做：
- 不做淺色／深色切換，只有深色（Claude 的決定，理由：使用者沒提，切換要每個顏色做兩套，工作量加倍）。
- 不改任何功能、文字內容、API 行為；數字列是唯一的新功能。
- 不加圖示庫、動畫庫、元件庫。
- PWA（s24）不在這次範圍。

失敗條件（就算畫面能跑也算失敗）：
- 看起來像套版或「AI 做的」：側欄色條、外框標籤、膠囊按鈕、大陰影、毛玻璃、高飽和色。
- 有任何看不清楚的字（次要文字對比低於 4.5:1）。
- 警告、錯誤、「需人工確認」在深色底不夠醒目（違反硬性規則 8）。
- 卡片少了表格原本有的資訊或操作。
- 現有測試有任何一個被刪掉而不是改寫。

## 3. 限制

- CSP：`style-src 'self'`、`font-src 'self'`（`src/mir/api/routes_web.py`）。字體檔必須打包進前端，不能連 Google Fonts。
- 正式模式的 `/assets/` 是明確路由（不用 StaticFiles）。要確認 `.woff2` 能用正確的 Content-Type 送出，必要時改路由並加測試。
- client 用 Mac 瀏覽器（Safari 或 Chrome）；開發在 Windows。系統黑體在兩邊長得不同（蘋方／微軟正黑體），所以標題用網頁字體統一。
- 顏色目前寫死在約 25 個元件、457 處 Tailwind 顏色 class（slate、white、red、amber、orange、sky、green、blue）。
- 有 8 個測試檔檢查 class 或表格結構（例如 `text-red-900`、`text-orange-700`、`bg-red-50`、`opacity-60`、`font-bold`、表格的格子）。改 class 時要跟著改測試，不能刪測試。
- 測試一次跑一種（pytest、Vitest、e2e 不同時跑）。

## 4. 做法比較（請使用者選）

**做法一：先建主題色（semantic tokens），再逐個元件換掉寫死的顏色（Claude 推薦）**
在 `web/src/index.css` 的 `@theme` 定義有意義的顏色名稱，例如 `bg`、`surface`、`text`、`text-sub`、`line`、`sage`、`sand`、`danger`、`warn`，元件改用 `bg-surface`、`text-sub` 這類 class。
- 好處：以後改色只改一個地方；每個顏色的用途清楚；測試可以檢查「錯誤用 danger 色」而不是某個色號。
- 代價：要動全部 25 個元件，大約 1.5–2 天。

**做法二：直接把 Tailwind 的 slate、red 等色票改成深色值**
在 `@theme` 把 `--color-slate-*`、`--color-red-*` 等改成深色版，元件幾乎不用改。
- 好處：快，大約半天。
- 代價：名稱和顏色對不上（`bg-white` 不會變深、`bg-red-50` 變成深紅），之後很難維護；版面、卡片、數字列還是要另外改。不推薦。

**做法三：保留淺色，每個 class 加 `dark:` 版本**
- 代價：class 數量加倍；使用者沒要淺色。不推薦。

## 5. 主題色（做法一的名稱對照）

| 名稱 | 值 | 用在 |
|---|---|---|
| `bg` | `#1C1C1B` | 頁面底色 |
| `surface` | `#232322` | 卡片、目前頁面、上方列、輸入框底 |
| `text` | `#EEEDE9` | 主要文字、數字、已完成按鈕底 |
| `text-sub` | `#B5B4AE` | 次要文字、側欄未選項目、日期、說明 |
| `line` | `rgba(255,255,255,.07)` | 卡片與區塊邊框 |
| `line-strong` | `rgba(255,255,255,.16)` | 按鈕、輸入框邊框 |
| `sage` | `#A9B59B` | 只給「相關度 高」 |
| `sand` | `#C8B48E` | 只給「相關度 中」 |
| `danger` | 文字 `#E3B4AE`；提示框底 `#C2908A` 20% 透明、標籤底 16% 透明；沒有邊框 | 錯誤、存檔失敗、超過上限、「需人工確認」標籤、失敗的表格列（列底 10%）（使用者看樣張選 B） |
| `warn` | 文字 `#E2C99A`；提示框底 `#C8A86E` 18% 透明、標籤底 16% 透明；沒有邊框 | 警告提示、報告卡片裡的警告文字、「僅依搜尋摘要」「內部購買，僅限內部使用」標籤（使用者看樣張選 B） |
| `focus` | `rgba(238,237,233,.7)` 2px 外框 | 鍵盤焦點（取代現在的 `ring-sky-500`） |

對比（樣張實測）：`danger` 字在提示框底 6.6:1、`warn` 字在提示框底 7.6:1、`danger` 標籤在卡片底 6.6:1、`text-sub` 在卡片底 7.6:1。

連結（原文連結等）：`text` 顏色加底線，不用藍色。

## 6. 各部分怎麼改

- **上方列與側欄**：底色 `bg`，分隔用 `line`。側欄目前頁面只用 `surface` 底色，不加色條。「尚未開放」標籤改成分類那種淡灰底。
- **按鈕**：全部中性樣式（`line-strong` 邊框、`text` 字）。目前的 `bg-sky-700` 主要按鈕（例如登入、立即執行一次、匯出）也改成中性，但字重 600 以區分主次（Claude 的決定，理由：規範說按鈕不上色）。危險動作若有，用 `danger` 文字色。
- **輸入框、下拉選單、勾選框**：`surface` 底、`line-strong` 邊框；整站 `color-scheme: dark` 讓瀏覽器原生元件也變深。
- **提示訊息**（存檔失敗、清單更新失敗、每月花費超過上限、匯出警告）：用 `danger`／`warn` 的淡底加亮色字，沒有邊框（和標籤同一套），圓角 8、內距 10/12。
- **狀態標籤**（Claude 提議，使用者看樣張採用）：紅（`danger`）只給「需人工確認」；沙黃（`warn`）給「僅依搜尋摘要」「內部購買，僅限內部使用」；其他（近似重複、內容不足、已排除、待摘要、可用於電子報、AI 判斷相關度低、「篩選後已不符合」）一律分類那種淡灰底。原本藍色的「待摘要」、綠色的「可用於電子報」改灰，因為鼠尾草綠只給相關度高。相關度：高＝鼠尾草綠、中＝暖沙、低／無關／未篩選＝淡灰。
- **表格**：只有挑選頁改卡片。即時動態、設定頁「最近執行」等其他表格保留表格，改深色：表頭 `text-sub`、列之間 `line` 分隔、錯誤列用 `danger` 淡底（10%）加 `danger` 字；「成功」等正常狀態不上色。設定頁的各區塊（例如「立即執行一次」）用卡片包起來。
- **報告詳細頁、電子報預覽**：內文行高放寬（1.7），段落之間留白；數字對照的灰字「對照省略」改用 `text-sub`（不能再暗）。

## 7. 挑選頁

### 7.1 數字列

- 位置：標題「挑選與歸類」正下方，匯出按鈕仍在標題右邊。原本的「共 N 篇，第 x / y 頁」保留在清單上方。
- 樣式：「待挑選 14　本週新增 21」，數字與文字同大、不上色、只有數字加粗變 `text`，`tabular-nums`。hover 時文字加底線。
- 點「待挑選」：套用「決定 = 還沒決定」。點「本週新增」：套用「找到日期 ≥ 本週一（台灣時間）」。兩者都是現有的篩選條件，不改 API 行為。
- 數字怎麼算（Claude 的決定，可改）：用現有清單 API 加對應篩選、每頁 1 筆，讀回傳的 `total`；相關度沿用預設（高、中）、不受使用者目前其他篩選影響。這樣不用改後端。載入失敗時數字位置顯示「—」並在 console 記錄錯誤，不能顯示 0。

### 7.2 卡片

- 每篇一張卡片：`surface` 底、`line` 邊框、圓角 12、內距 18/20、卡片間距 12。
- 卡片要包含現在表格四欄的全部內容：
  - 標題（思源黑體 500，連到報告詳細頁）
  - 狀態（相關度淡色塊、分類淡灰底、日期，以及現有的其他狀態標示）
  - 讀者（目前 `font-bold` 標出主要讀者的邏輯保留）
  - 決定與分類（採用／不採用、子資料夾選擇，即現有的 `CurationControls`）
- 存檔中淡化（`opacity-60`）、篩選後已不符合等現有行為全部保留。
- 排法（使用者看第二輪樣張選 B「上下兩段」）：
  - 上段：第一行標題（左）與日期（右，`text-sub`、`tabular-nums`；日期移到標題右邊是 Claude 加的，使用者採用）；第二行來源網域 · 主題 ID（`text-sub` 小字）；摘要預覽（`text-sub`，不截斷）；警告文字（`warn` 色，每條一行）；標籤列（相關度、其他狀態標籤；「篩選後已不符合」的淡灰標籤也放這一列）。
  - 一條 `line` 細線分隔。
  - 下段一排：左邊讀者分數（`業務 2 · 研發 1 · PM 3 · 主管 2`，主要讀者加粗變 `text`），右邊 `CurationControls`（採用／不採用／未決定的分段按鈕，選中的用 `text` 實心底、深色字；文件庫、子資料夾下拉選單）。空間不夠時右邊整組換到下一行。
- 寬度：不再需要 `min-w-[1000px]`。

## 8. 字體

- 用 npm 套件 `@fontsource/noto-sans-tc`（Claude 的提議）：字體檔照字元範圍切成很多小檔（`unicode-range`），瀏覽器只下載畫面上用到的字，打包後放在 `/assets/`，符合 CSP。
- 只載 500 與 600 兩個字重，只用在頁面標題（600）和報告標題（500）。其他文字維持系統黑體。
- 安裝照專案規則：`npm install --save-exact`、commit `package-lock.json`、跑 `npm audit`（高風險 0）。
- 要量打包後的大小與第一次開頁要下載多少，寫進完成紀錄。

## 9. 驗收

- Vitest、e2e、pytest 全過（依序跑）；檢查 class 的測試改成檢查主題色名稱，不刪測試。
- 數字列：新增 Vitest（數字顯示、點了套用篩選、載入失敗顯示「—」）與 e2e（點「待挑選」後清單只剩還沒決定的）。
- 卡片：現有挑選頁的 e2e（採用、不採用、分類、淡化、換頁）全部改寫成用卡片也能過。
- 對比：所有文字顏色與底色組合算對比，至少 4.5:1，結果寫進完成紀錄。
- 使用者在 Mac 瀏覽器看過每一頁，確認沒有看不清的字、警告夠醒目。
- 有 `prefers-reduced-motion` 時沒有縮放動畫。

## 10. 時間與花費

- 不花錢：不呼叫 Claude API、不用 Tavily。
- 估時（照 CLAUDE.md 經理加 worker 的做法，worker 用 Sonnet、最多 3 個）：
  1. 主題色與字體：半天
  2. 共用元件、上方列、側欄、按鈕、提示訊息：半天到一天
  3. 各頁套用：一天
  4. 挑選頁卡片與數字列：一天（卡片排法樣張先給使用者確認）
  5. 審查、改測試、對比檢查：半天
- 部署到 Agent37 另外問使用者。

## 11. 開發方法

這次主要是改外觀，不完全適用 AI x BDD。數字列與卡片是有明確行為的部分：先寫 `docs/features/ui_curate.feature`（數字列、點擊篩選、卡片保留所有操作），使用者確認後照 AI x BDD 走；其他純外觀部分照一般做法，以 reviewer 加使用者目視驗收。

## 12. 留給實作的人決定

- 主題色在 Tailwind 裡的確切名稱。
- 各頁間距的細節，只要遵守 CLAUDE.md 的規範。
- 即時動態等其他表格的欄寬。

## 13. 需要使用者確認

1. 做法一（主題色）可以嗎？
2. 只做深色、不做淺色切換，可以嗎？
3. 錯誤與警告的顏色（第 5 節 `danger`、`warn`）先做一張樣張給你看，可以嗎？
4. 原本藍色的主要按鈕（登入、立即執行一次、匯出）也改中性色，只用字重區分，可以嗎？
5. 數字列不受目前篩選影響（永遠是全部報告的待挑選數），可以嗎？

## 14. 完成紀錄（2026-12-06）

- 實作照計畫 `docs/superpowers/plans/2026-12-05-ui-dark-redesign.md`：經理 Claude 加 Sonnet worker，每個檢查點唯讀 reviewer，挑選頁卡片另加資安 reviewer。過程與審查找到的問題在 `docs/memory/STATUS.md`「2026-12-06 UI 深色改版實作」。
- 使用者 2026-12-06 目視驗收通過。驗收後使用者決定加「已採用 N」（UC-14，見第 3 節與 `docs/features/ui_curate.feature`）；「已用於電子報」自動標示改版上線後另開一步。
- 第 13 節的 5 個問題都照提議做（主題色、只做深色、提示色先做樣張、主要按鈕改中性色、數字列不受篩選影響）。

### 對比（`web/src/lib/theme.test.ts` 檢查的組合，WCAG 對比，至少 4.5:1）

| 組合 | 對比 |
| --- | --- |
| 主要文字 `fg` 在頁面底 `canvas` | 14.56 |
| 主要文字 `fg` 在卡片 `surface` | 13.43 |
| 次要文字 `fg-sub` 在頁面底 | 8.21 |
| 次要文字 `fg-sub` 在卡片 | 7.57 |
| 錯誤字 `danger` 在頁面底／卡片 | 9.26／8.54 |
| 警告字 `warn` 在頁面底／卡片 | 10.60／9.78 |
| 鼠尾草綠 `sage` 在頁面底／卡片 | 7.93／7.32 |
| 暖沙 `sand` 在頁面底／卡片 | 8.43／7.77 |
| 錯誤提示：`danger` 在 `danger-base` 20% 底 | 6.65 |
| 警告提示：`warn` 在 `warn-base` 18% 底 | 7.55 |
| 標籤：`danger`／`warn` 在 16% 底（卡片上） | 6.59／7.24 |
| 標籤：相關度高 `sage`、中 `sand` 在 14% 底（卡片上） | 5.58／5.86 |
| 淡化 85% 的卡片：`fg`／`fg-sub` | 10.09／5.86 |
| 淡化 85% 的卡片：`danger`／`warn` 文字 | 6.56／7.45 |
| 淡化 85% 的卡片：`danger`／`warn` 標籤 | 5.32／5.80 |
| 淡化 85% 的卡片：`sage`／`sand` 標籤 | 4.55／4.74（最低的一組；75% 時只有約 3.9／4.1，所以改 85%） |

錯誤與警告字用較亮的 `danger` `#E3B4AE`、`warn` `#E2C99A`；CLAUDE.md 的 `#C2908A` 與暖沙系警告色只當提示和標籤的底色（`danger-base`、`warn-base`）。

### 大小（`npm run build` 後的 `web/dist/assets`）

- 全部 5.6 MB；其中字型 216 個 woff2，共約 4.9 MB（`du` 算法；STATUS 記的 4.66 MB 是位元組總和）。
- 瀏覽器只下載畫面用到的字型子集（unicode-range）；只打包 woff2，不打包 woff；小字型不內嵌成 `data:`（CSP `font-src 'self'`）。
- JS 主檔 376 kB（gzip 115 kB），CSS 230 kB（gzip 82 kB；大部分是字型的 `@font-face`）。

### 情境編號對照測試（`docs/features/ui_curate.feature`）

測試名稱以情境編號開頭；`web/src/test/uiCurateScenarios.test.ts` 檢查每個編號都有測試、沒有打錯的編號，且 UC-01、03、04、09、11、12、14 有瀏覽器（Playwright）測試。括號內是該檔帶這個編號的測試數。

| 情境 | 測試檔 |
| --- | --- |
| UC-01 數字列顯示 | `CurateCounts.test.tsx`（2）、`CuratePage.test.tsx`（1）、`e2e/ui-curate.spec.ts`（1） |
| UC-02 數字不受篩選影響 | `CurateCounts.test.tsx`（2）、`CuratePage.test.tsx`（2）、`e2e/ui-curate.spec.ts`（1） |
| UC-03 點待挑選 | `CurateCounts.test.tsx`（2）、`CuratePage.test.tsx`（1）、`e2e/ui-curate.spec.ts`（1） |
| UC-04 點本週新增 | `CurateCounts.test.tsx`（1）、`CuratePage.test.tsx`（1）、`e2e/ui-curate.spec.ts`（1） |
| UC-05 本週一用台灣時間 | `week.test.ts`（8）、`CurateCounts.test.tsx`（1）、`CuratePage.test.tsx`（1）；後端「找到日期」另有 pytest（`tests/test_api.py`） |
| UC-06 載入失敗顯示「—」 | `CurateCounts.test.tsx`（5）、`CuratePage.test.tsx`（2）、`e2e/ui-curate.spec.ts`（1） |
| UC-07 存檔後數字更新 | `CurateCounts.test.tsx`（3）、`CuratePage.test.tsx`（2）、`e2e/ui-curate.spec.ts`（1） |
| UC-08 卡片保留四欄內容 | `CurateCard.test.tsx`（6）、`CuratePage.test.tsx`（2）、`e2e/ui-curate.spec.ts`（1） |
| UC-09 卡片上採用與分類 | `CuratePage.test.tsx`（2）、`e2e/ui-curate.spec.ts`（1） |
| UC-10 不符合篩選的卡片淡化 | `CurateCard.test.tsx`（4）、`CuratePage.test.tsx`（1）、`e2e/ui-curate.spec.ts`（3）、`theme.test.ts`（淡化對比） |
| UC-11 換頁 | `CuratePage.test.tsx`（1）、`e2e/ui-curate.spec.ts`（1） |
| UC-12 手機寬度 | `CurateCard.test.tsx`（2）、`e2e/ui-curate.spec.ts`（1） |
| UC-13 標籤顏色 | `Badges.test.tsx`（5）、`CurateCard.test.tsx`（7） |
| UC-14 已採用 N | `CurateCounts.test.tsx`（4）、`CuratePage.test.tsx`（1）、`e2e/ui-curate.spec.ts`（1） |

### 最後一次測試（分支 `feat/ui-dark`，一次只跑一種）

- pytest：2372 passed、2 skipped（UC-14 沒改後端，沒有重跑）。
- Vitest：624 passed；`npm run build` 成功；`tsc --noEmit` 0 錯誤。
- e2e（Chromium、WebKit）：89 passed、1 skipped。
- e2e 輔助：WebKit 換頁時中斷自己的 `/api/` 請求，會報「… cannot load … due to access control checks.」；`collectPageErrors` 只在 WebKit 忽略這句（`curate-filters` 偶爾因此失敗）。

