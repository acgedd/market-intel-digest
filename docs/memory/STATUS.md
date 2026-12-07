# 目前進度

最後更新：2026-12-07 凌晨（動態設計已部署到 Agent37；見「2026-12-07 動態設計 motion」）

## 交接（給下一個 session）

- 現況：GitHub main 與 Agent37 都是動態設計版（Agent37 程式 `f04d6ef`，之後的 main commit 只有文件）；只有 `.claude/` 沒進 Git。
- 等使用者：
  1. 用 Mac 的 Safari 看一次動態（挑選頁按採用、設定頁存檔）。
  2. 2026-12-07 週一 03:00 第一次正式排程（第一次用新程式跑），跑完看設定頁「最近執行」。
  3. 選英文字體後做 i18n L-14。
- 之後（都先問）：見下面「之後（都先問）」的清單（B「已用於電子報」、Release、公開 repo、s27 驗收、投稿）。
- 使用者 2026-12-07 問過怎麼取消已採用的報告：數字列點「已採用 N」，在那篇按「未決定」（或「不採用」）。
- 還留著的舊 worktree：`mgr-ui`（`feat/ui-dark`，已合進 main）、舊分支 `feat/s20` 與 4 個 s20 的 `worktree-agent-*`；刪前先問。

## 2026-12-07 動態設計 motion（完成並部署，等使用者用眼睛看一次）

- 使用者 2026-12-06 決定：每個成功的動作同時有原地的勾和右下角通知；連續成功合併計數（「已採用 3 篇」）；參考 buck.co；套件 motion.dev；計畫、實作、部署交給 Claude（不做並排樣張）。
- 做法：設計文件 `docs/superpowers/specs/2026-12-06-motion-design.md`；例子 `docs/features/motion.feature`（M-01–M-16，Claude 寫好直接做）。Claude 自己寫程式（worktree `.claude/worktrees/motion`，分支 `feat/motion`），一個 Sonnet reviewer 審兩輪（第一輪 2 個中：斷線後確認已存的通知沒有、沒測試；修好後 APPROVE）。
- 內容：通知（`lib/toasts.tsx`，16 種，3 秒、滑鼠停著暫停、最多 3 張、手機在頁首下方）；勾（`SavedTick`）；換頁淡入、標題從遮罩滑上來（`PageTitle`）、挑選頁前 10 張卡片依序淡入、數字列淡入、提示淡入；減少動態時沒有位移（`useStart`）。CSP 不變（不用會插 `<style>` 的 popLayout）。
- 測試：Vitest 830 過 1 跳過；build；e2e 155 過（Chromium、WebKit，新增 `e2e/motion.spec.ts`）；pytest 2496 過 2 跳過；`verify_deploy_bundle.py --browser` 624 項全過（瀏覽器檢查加了 M-15：在真的 CSP 下按採用）。JS gzip 115 kB → 172 kB（motion 套件）。
- 部署（00:45–01:00 台灣時間，Claude 經 SSH，使用者在計畫裡授權）：main `f04d6ef` 已 push；`-CodeOnly` 包 5.24 MB，md5 `80a348b6…2d13` 上傳後一致；舊包改名 `~/mir-update-65776f3.tar.gz`；沒有蒐集在跑；備份 `~/mir-db-backups/mir-20261206-164842.db`（integrity ok，reports 1051、activity_log 5378）；舊版 `~/mir-old` = `65776f3`；migrate 已是最新；啟動 PID 1978。
- 檢查：本機 200/200/404/404/404/401；公開網址各頁 200、`/api/reports`、`/api/auth/me` 401、`/.env`、`/docs`、`/data/mir.db` 404；CSP meta 1；新 JS 200 且含 `toast.adopt_n`；只有 1 個伺服器；server.log 沒錯誤、沒 key；`MIR_SCHEDULER=true`、`MIR_KEYWORDS` 還在。
- 下一步：請使用者在 Mac 的 Safari 看一次（挑選頁按採用、設定頁存檔）；週一 03:00 排程照常（看設定頁「最近執行」）。worktree `.claude/worktrees/motion` 與分支 `feat/motion` 已刪（使用者 2026-12-07 同意；先停掉本機檢查留下的 Vite 行程）。

## 2026-12-06 介面中英切換部署（完成）

- 使用者 2026-12-06 晚上：每頁中英兩版都看過，說「直接開始部屬」。main 快轉到 `65776f3`（= feat/i18n），已 push。
- Claude 經 SSH 照 `deploy_agent37.md` 第 11 節部署（23:39 台灣時間）：
  - `-CodeOnly -KeywordsPath` 打包 commit `65776f3`（5.19 MB，md5 `caedff05…005c`），上傳後 md5 相同、包內沒有資料庫；舊包改名 `~/mir-update-4e54b17.tar.gz`。
  - 確認沒有蒐集在跑；停止伺服器；備份 `~/mir-db-backups/mir-20261206-153902.db`（integrity ok，reports 1051、activity_log 5377）。
  - 換程式（舊版 `~/mir-old` = `4e54b17`）；migrate 新增 `activity_log.reason_code`、`reason_params`（升級前備份 `~/mir/data/mir.before-migrate-20261206-153930.db`）；啟動 PID 1815。
- 檢查：本機 200/200/404/404/404/401；錯誤回應帶 `code`；公開網址 health、login、curate、upload、settings、activity、newsletter 200，`/api/reports`、`/api/auth/me` 401，`/.env`、`/docs`、`/data/mir.db` 404；CSP meta 1 個；JS、CSS 200，JS 內有 Need to review、Review & Classify、Needs manual check；只有 1 個伺服器；server.log 沒錯誤、沒 key；`MIR_SCHEDULER=true`、`MIR_KEYWORDS` 還在。
- 告訴 client：網站預設英文，Settings → Language 可切中文；AI 內容仍是中文；英文字體選定後（L-14）下次更新一起上。
- 下一步：2026-12-07 週一 03:00 第一次正式排程（第一次用新程式跑），跑完看設定頁「最近執行」；使用者選英文字體後做 L-14。
- 2026-12-06 清理（使用者同意）：`mgr-i18n` 與 6 個 i18n worker worktree、分支刪除（都已合進 main；先拆 junction，主目錄 `.venv` 14535 個檔、`web/node_modules` 不變）。還留著：`mgr-ui`（`feat/ui-dark`，已合進 main）與舊分支 `feat/s20`、4 個 s20 的 `worktree-agent-*`（之前的，刪前先問）。

## 2026-12-06 介面中英切換 i18n（做完、全部測試通過，等使用者目視驗收）

- 分支 `feat/i18n`（經理 worktree `.claude/worktrees/mgr-i18n`），還沒合進 main、還沒 push、還沒部署。
- 使用者決定：只改介面（含後端顯示在畫面上的訊息）、設定頁可中英切換、D1–D6 照建議（預設 English、存瀏覽器、只在設定頁切、字體使用者選、電子報 Markdown 不換、固定值只在顯示時翻）；「待挑選」= Need to review，「需人工確認」改 Needs manual check。
- 做法：AI x BDD。例子 `docs/features/i18n.feature`（L-01–L-15）；計畫 `docs/planning/i18n_plan.md`（3.4 介面合約、3.4.1 經理補充）。QA 先寫測試鎖定（`7ece1b7`，之後經理核准修正三次：`74b8415`、`1a3f200`，都是測試本身寫錯，經 RD 舉證、QA 驗證）；RD：A 前端機制、C1 後端代碼（兩輪）、B 挑選／報告詳細／電子報、C2 上傳／即時動態／設定、e2e 修正。每個檢查點 reviewer 審過，C1 另加資安審查（通過）。
- 規則：中文模式顯示後端原本的中文（保證和改版前一樣）；英文模式用代碼翻，翻不出來退回後端原文（`backendText`）。
- 資料庫：`activity_log` 加 `reason_code`、`reason_params`；伺服器部署要先 `python -m mir.api migrate`。
- 測試（經理依序跑）：pytest 2496 過 2 跳過（分 4 批，第一次整套跑時電腦記憶體不足被系統停掉）；Vitest 782 過 1 跳過（L-14 等字體）；build；e2e 147 過 1 跳過；`verify_deploy_bundle.py --browser` 624 項全過（瀏覽器檢查改成從中文開始，另加英文 L-03 檢查，`b7220ae`）。
- 已知限制：品質備註同時有多種問題（`quality.note.other`）英文模式仍顯示中文；上傳頁「最近上傳」錯誤英文只顯示 Processing failed.；舊的動態紀錄、AI 內容、主題名稱、報告標題是中文資料；電子報分頁標題保留舊判斷（QA 測試用 ASCII 標題）。
- 等使用者：本機看中英兩版（後端 8000 用 worktree 程式與 `$env:TEMP\mir-i18n-review.db`，前端 5173）；選英文字體後做 L-14。
- 之後（都先問）：merge main → push → 部署 Agent37（要 migrate）。

## 2026-12-06 CSP 修正部署（完成，等使用者 Safari 看一次）

- 使用者核准計畫後，Claude 經 SSH 照 `deploy_agent37.md` 第 11 節部署（14:56 台灣時間）。
  - `-CodeOnly -KeywordsPath` 打包 commit `4e54b17`（比 `3f0f914` 只多文件；5.11 MB，md5 `d411dfb7…ebf6f`）；上傳後 md5 相同、包內沒有資料庫。舊包改名 `~/mir-update-ac0d420.tar.gz`。
  - 確認沒有蒐集在跑；停止伺服器；備份 `~/mir-db-backups/mir-20261206-065635.db`（integrity ok，reports 1051、activity_log 5376）。
  - 換程式（舊版 `~/mir-old` = `ac0d420`，前一個改名 `mir-old-<時間>`）；migrate 顯示已是最新；啟動 PID 1610。
- 檢查（公開網址從本機電腦打）：health、`/login`、`/curate`、`/upload`、`/settings` 200；未登入 `/api/reports`、`/api/auth/me` 401；`/.env`、`/docs`、`/data/mir.db` 404；JS、CSS、woff2 字型 200。
  - CSP：`/login` 有 1 個 CSP meta，內容 `default-src 'self'; script-src 'self'; … form-action 'self'`，沒有 frame-ancestors；回應標頭仍是代理的 `frame-ancestors *`（預期，防嵌入靠 `FramedNotice`）。
  - 伺服器：只有 1 個伺服器；server.log 沒錯誤、沒 key；`.env` 的 `MIR_SCHEDULER=true`、`MIR_KEYWORDS` 還在。
- 注意：公開網址是 `8e9895a4…agent37.app`，不是 SSH 主機名 `8i5z93vsk3.agent37.app`（後者的 https 要 `X-Agent37-Key`，一律 401）。第 10 節的 curl 檢查要用公開網址。
- 下一步：
  1. 使用者用 Safari 開公開網址看一次（登入、挑選頁、字型）。
  2. 2026-12-07 週一 03:00 第一次正式排程：跑完看設定頁「最近執行」。
  3. 之後照下面「之後（都先問）」。

## 先前的交接（2026-12-06 下午，部署前）

- 現況：
  - GitHub main = `3f0f914`（工作區乾淨，只有 `.claude/` 沒進 Git）。
  - Agent37 跑 `ac0d420`（UI 深色改版、「已採用 N」）。CSP 修正（`9b3e897` 起，到 `3f0f914`）還沒部署：公開網址的 CSP 仍被代理換成 `frame-ancestors *`。
  - worktree 只剩 `.claude/worktrees/mgr-ui`（`feat/ui-dark`，已合進 main，可刪，刪前先問）。
- **下一步 1：部署 CSP 修正到 Agent37。** 使用者 2026-12-06 說「可以 開始部屬」，隨後打斷，要先 /clear 再部署；新的 session 開工前再跟使用者確認一次。
  - 照 `deploy_agent37.md` 第 11 節（`-CodeOnly -KeywordsPath "data\MIR_報告關鍵字清單_v1.xlsx"`），不用 migrate，`.env` 不用加欄位。伺服器上舊包 `~/mir-update.tar.gz`（`ac0d420`）先改名 `~/mir-update-ac0d420.tar.gz`。
  - 部署前確認沒有蒐集在跑（設定頁「最近執行」、`ps -ef | grep '[s]cheduled-run'`）；避開週一 03:00 之後幾個小時。
  - 部署後檢查：上次那組（公開網址各頁 200、未登入 API 401、`/.env` `/docs` 404、只有 1 個伺服器、server.log 沒錯誤沒 key、`MIR_SCHEDULER=true` 還在），加上第 10 節新的一條：`curl -s https://<公開網址>/login | grep -c 'http-equiv="Content-Security-Policy"'` 要是 `1`。請使用者用 Safari 看一次。
  - Claude 連線方法（上次用的小工具在 scratchpad，可能已被清掉，要重寫）：Python 從主目錄 `.env` 讀 `AGENT37_API_KEY` 到記憶體（不印），執行 `C:\Windows\System32\OpenSSH\ssh.exe -o BatchMode=yes -o LogLevel=ERROR root@8i5z93vsk3.agent37.app "su - node -s /bin/sh -c 'sh -s'"`，指令從 stdin 送。**stdin 一定要用 bytes**（Windows 的文字模式會把換行變成 CRLF，伺服器的 sh 會壞）；輸出遮蔽像 key 的字串。上傳打包檔：同樣方式，遠端執行 `cat > ~/mir-update.tar.gz.part && mv …`，再比對 md5。各段指令直接從 `deploy_agent37.md` 的程式區塊抽出來執行（停止伺服器那段**不要**在前面加 `set -e`，裡面的 `grep` 找不到會回傳 1）。
- 下一步 2：2026-12-07 週一 03:00 第一次正式排程，跑完看設定頁「最近執行」是成功還是已中斷。
- 之後（都先問）：
  - B「已用於電子報」：照 AI x BDD 先寫例子（約 1 天，不花 AI 費用）。
  - 使用者想加 motion design 與小小的 sound design：先做並排樣張（動態 150–250ms、`prefers-reduced-motion` 關掉；音效預設關、設定頁開、只用在少數事件、Safari 要先有使用者點擊、CSP 要加 `media-src 'self'`）。
  - Release：等 s27 驗收、投稿前打版本標記（例如 `v1.0`）；Package 不需要。
  - 公開 repo：還沒決定；掃描結果與建議在下面「2026-12-06 紀錄」。要先問 client、確認比賽規則。
  - s27 階段 2 驗收、投稿 s30–s33（截止 2026-12-31）；s24 PWA、s28、s29、n2、n4–n6 看時間。
- 已知偶發失敗：pytest `test_upload_api.py::test_fake_ai_mode_passes_the_key_check` 整套跑時失敗過一次（單獨、整檔重跑都過）；WebKit 的 access control checks 已在 `collectPageErrors` 處理。
- 連 Agent37、會花錢的動作，一律先問使用者。

## 2026-12-06 紀錄（UI 改版驗收與上線、CSP 修正、README、清理）

- 現況：
  - main 和伺服器沒變（伺服器跑 `5050a3d`）。
  - UI 深色改版全部做完，在分支 `feat/ui-dark`（經理 worktree `.claude/worktrees/mgr-ui`，最新 `03eca80` 加本次文件 commit），還沒合進 main、還沒 push、還沒部署。
  - 合併後的分支上依序跑完：pytest 2372 過 2 跳過、Vitest 619 全過、build 成功、e2e 87 過 1 跳過。
  - 字型 216 個 woff2，共 4.66 MB（瀏覽器只下載用到的子集）；`web/dist/assets` 共 5.27 MB。
- 2026-12-06：使用者目視驗收 OK；A 決定這次做、B 改版上線後另開一步。
  - A 已做完（未 commit）：數字列加「已採用 N」（UC-14），不限相關度（Claude 提議，feature 檔有標）；點了套用 decision=adopted、relevance=any。Vitest 624 全過、build 成功；e2e 全部跑一次 86 過、UC-14 兩個瀏覽器重跑通過。
  - WebKit 換頁中斷自己的 `/api/` 請求時報「… cannot load … due to access control checks.」（訊息裡網址寫成 `http: /…`），讓 `curate-filters`、`report-detail` 偶爾失敗；`e2e/helpers.ts` 的 `collectPageErrors` 改成只在 WebKit、只對同源 `/api/` 忽略這句（使用者同意）。
  - 完成紀錄寫在設計文件第 14 節（對比表、大小、UC 對照表）。最後一次：Vitest 624、build、tsc 0 錯誤、e2e 89 過 1 跳過。
  - `verify_deploy_bundle.py --browser` 615 項全部通過（commit `14330a6`，包 5.09 MB）。
  - 使用者同意後 main fast-forward 到 `14330a6`（main 上未 commit 的指路幾行照計畫丟掉）。
  - push：GitHub main `b8f845b..ac0d420`。
  - 部署 Agent37（使用者同意、說不用再問；Claude 經 SSH 照第 11 節做，2026-12-06 12:55 台灣時間）：
    - `-CodeOnly -KeywordsPath` 打包 commit `ac0d420`（5.1 MB，md5 `8fc52e79…e808`），上傳後 md5 相同、包內沒有資料庫；舊包改名 `~/mir-update-5050a3d.tar.gz`。
    - 確認沒有蒐集在跑；停止伺服器；備份 `~/mir-db-backups/mir-20261206-045516.db`（integrity ok，reports 1051、activity_log 5375）。
    - 換程式（舊版 `~/mir-old`，前一個改名 `mir-old-20261205-143032`）；migrate 顯示已是最新；啟動 PID 1367。
    - 檢查：公開網址 health、`/login`、`/curate`、`/upload`、`/settings` 200；未登入的 API 401；`/.env`、`/docs` 404；字型 216 個 woff2 可下載（`font/woff2`）、沒有 woff；只有 1 個伺服器；server.log 沒有錯誤、沒有 key；`.env` 的 `MIR_SCHEDULER=true`、`MIR_KEYWORDS` 都還在。
    - 部署時的小插曲：Claude 在停止那段前面多加了 `set -e`，文件那段的 `grep` 找不到程式時回傳 1，整段無聲結束（伺服器已停、pid 檔沒刪）；拿掉 `set -e` 照原樣重跑就好。文件本身沒問題。
  - 新發現（還沒處理，等使用者決定）：公開網址回應的 `Content-Security-Policy` 被 Agent37 代理換成 `frame-ancestors *`（伺服器本機 8000 的回應是程式自己的完整 CSP，含 `font-src 'self'`、`frame-ancestors 'none'`）。所以對外 CSP 沒有生效，也沒有防被嵌入。功能正常；應該是第一次上線就這樣。
  - 伺服器備份照舊保留：`~/mir-db-backups/`、`~/mir-old`、`~/mir-old-*`、`~/mir-backup-20261129-035103*`、`~/mir-update-*.tar.gz`。
- 下一步：
  1. 使用者在 Safari 開公開網址看一次深色畫面與「已採用 N」。
  2. 2026-12-07 週一 03:00 第一次正式排程：跑完看設定頁「最近執行」。
  3. 決定 CSP 被代理換掉的問題要不要處理（例如問 Agent37 能不能保留程式的 CSP，或改用 `<meta>` CSP，`<meta>` 不能設 frame-ancestors）。
  4. B「已用於電子報」：照 AI x BDD 先寫例子給使用者看（約 1 天，不花 AI 費用）。
  5. （已完成，使用者同意）清理 worker worktree：13 個 `agent-*` worktree 與分支刪除（都已在 main；先拆掉指向主目錄 `.venv` 的 junction，主目錄 `.venv` 檔案數不變）。留著經理的 `mgr-ui`（已合進 main）。
- 2026-12-06 公開網址 CSP 被代理換掉：照 AI x BDD 修好（分支 `fix/csp-meta`，使用者同意計畫）。
  - 例子 `docs/features/csp_proxy.feature`（C-01～C-08）；QA 測試先寫並鎖定 `9e2bf67`（寫完時 C-01、C-03 失敗，前端測試因模組不存在而失敗）。
  - QA 測試環境修正 `a42c365`（經理決定，獨立 commit）：Chromium 的區域網路存取檢查不准假的外部網站用 iframe 載入 127.0.0.1，C-06 的 iframe 根本沒載入；只在 `web/e2e/framed.spec.ts` 關掉這項檢查（`--disable-features=LocalNetworkAccessChecks`），測的行為不變。
  - RD `9b3e897`：伺服器啟動時把 CSP（去掉 frame-ancestors）寫成 meta 插進 `index.html`（`routes_web.with_csp_meta`，壞的 index.html 拒絕啟動）；被嵌入時 `main.tsx` 只畫 `FramedNotice`。部署包驗證改成「index.html 加一個 CSP meta」。
  - 資安 reviewer（Sonnet）：可以合併，沒有 critical／high。修了 low：C-04 分別確認行內程式與外站程式都被擋。medium（SameSite 看的是註冊網域，若 Agent37 讓客戶共用上層網域，cookie 這一層變弱；防嵌入程式是主要防線）記在 feature 檔。
  - 情境對照：C-01、C-02、C-03、C-05 → `tests/test_web_routes.py`（test_c01_…、test_c02_…、test_c03_…、test_c05_…）；C-04 → `scripts/verify_csp_browser.mjs` 的 step("C-04")（在 `verify_deploy_bundle.py --browser` 裡跑）；C-06、C-07 → `web/e2e/framed.spec.ts` 與 Vitest；C-08 → `web/src/lib/framed.test.ts`。`tests/test_csp_coverage.py` 檢查每個編號都有測試。
  - 測試：pytest 2384 過 1 跳過、1 個偶發失敗（`test_upload_api.py::test_fake_ai_mode_passes_the_key_check`，和這次無關；單獨與整檔重跑都過）；Vitest 633；build；e2e 新的 8 個全過、其他照舊；`verify_deploy_bundle.py --browser` 624 項全過（含 C-04）。
  - 已 push（GitHub main `9eaada1`）；使用者說先不要部署。
  - 下一步：部署 Agent37（等使用者說）；部署後在伺服器用 `curl` 確認公開網址的 HTML 有一個 CSP meta（`deploy_agent37.md` 第 10 節），請使用者用 Safari 看一次。
- 2026-12-06 README 改寫成英文（使用者同意，`04caea8`）：照目前功能寫，不放伺服器位址、client 名稱。
- 使用者問公開 repo 要藏什麼（還沒決定要不要公開）。Claude 掃描結果：
  - 一定要處理：255 個 commit 的作者 email 是使用者的 Gmail；Agent37 執行個體 ID 與公開網址（STATUS、ROADMAP、`deploy_walkthrough_beginner.md`）；`docs/evidence/` 的真實報告摘要與引用數字（版權）；client 名稱（15 個檔案）、14 家競爭者清單、照需求規格寫的規劃文件（要 client 同意）；使用者電腦的 Windows 路徑（含帳號名稱）。
  - 沒問題：沒有真的 key（歷史裡只有測試用假字串與範本）；`.env`、資料庫、Excel、`docs/requirements/`、`docs/competition/` 從沒進過 Git。
  - 建議：不要直接把這個 repo 改公開；另開公開 repo，放整理過的最新版、一個 commit、noreply email；先問 client，並確認比賽規則（截止前公開是否影響）。
- （舊）等使用者：用眼睛驗收新畫面。
  - 本機看法：後端用 worktree 的程式、暫存資料庫複本 `$env:TEMP\mir-ui-review.db`（mir.db 的複本，11/25 的舊資料，沒有上傳與電子報草稿），前端 `cd .claude\worktrees\mgr-ui\web; npm run dev`，開 http://127.0.0.1:5173/login。
  - 後端啟動指令見 CLAUDE.md「常用指令」那三行註解：worktree 沒有 `.env`，只把 4 個登入欄位讀進來，不載入 AI／搜尋 key，不會花錢。
  - 2026-12-06 上午 Claude 開的後端（8000）與前端（5173）可能還在跑；8000 被占用就先關掉那個 python 程序。
- 使用者說 OK 之後，依序做，每一步先問：
  1. 設計文件最後寫「完成紀錄」：對比表（`theme.test.ts` 的組合）、大小、UC 編號對照測試名稱表。
  2. `scripts\verify_deploy_bundle.py --browser`（要先 commit 乾淨）。
  3. merge 進 main → push → 部署 Agent37（`deploy_agent37.md` 的 `-CodeOnly`）。不用 migrate；後端有改的是「找到日期」用台灣時間、日期參數範圍 422、`omitted_reason()`。
  4. 清理這次的 worker worktree（`.claude/worktrees/agent-adccfe2…`、`agent-ad7eaf8…`、`agent-a47e084…`、`agent-a98258e…`、`agent-ac83d9b…`、`agent-a4c583d…`）；舊的 s23 worktree 照舊待確認。
- 電子報舊報告問題（使用者 2026-12-06 提出）：電子報從「所有已採用」挑，舊報告不取消就一直被選。
  - A：數字列加「已採用 N」，點了只看已採用的，方便取消。
  - B：產生電子報後自動標「已用於電子報」，下一期預設不放（卡片淡灰標籤「已用於 12/08 電子報」，可手動加回）；要改後端與電子報選取規則。
  - Claude 建議：A 放進這次改版（UC-14，約半小時）；B 改版上線後另開一步，照 BDD 先寫例子，約 1 天，不花 AI 費用。
  - 使用者已決定 B 的定義：「產生過電子報就算」。
  - 還沒確認「A 現在做、B 另開一步」；開工前要先問。
- 等著看：2026-12-07 週一 03:00 第一次正式每週排程；跑完看設定頁「最近執行」是「成功」還是「已中斷」。
- 之後：s27 階段 2 驗收、投稿 s30–s33（截止 2026-12-31）；s24 PWA、s28、s29、n2、n4–n6 看時間。
- 連 Agent37 前一律先問使用者。WebKit 偶爾不穩定的 e2e 仍見「s20 上傳頁完成」一節（這次全過）。

## 2026-12-06 UI 深色改版實作（完成，等目視驗收）

- 做法：照計畫 `docs/superpowers/plans/2026-12-05-ui-dark-redesign.md`，經理 Claude 加 Sonnet worker：A（任務 1–3a）、B（3b、5）、QA（4a）、RD（4b）；每個檢查點唯讀 reviewer，4b 另加資安 reviewer。
- merge 順序：任務 1–2 `2f6be3d`、3b `3ec4d87`、3a `6de8e3e`、5 `d5114f5`、4a+4b `03eca80`。QA 鎖定基準 `c3df150`（RD 沒改任何 QA 測試檔，經理自己用 git diff 核對）。
- 第二輪樣張（`.superpowers/brainstorm/5136-1796482932/content/dark-round2.html`）：使用者選提示淡底無框、卡片上下兩段、其他頁全部採用。
- 審查找到並修掉：
  - 3a 兩個 medium：勾選框打勾是瀏覽器藍色（加 `accent-fg`）；即時動態浮動按鈕 hover 半透明。
  - 4b 資安 low：極端日期回 500（改 422）；小字型被內嵌成 `data:` 會被 CSP 擋（共 8 個）。
  - 其他 low：停用按鈕看不出來、上傳頁日期在舊 Safari、live region、數字列中止查詢等。
- 實作中發現並修掉：
  - `web/index.html` 的 body 還是淺灰底。
  - fontsource 連 `.woff` 一起打包，白帶 5.9 MB。
  - 「找到日期」用 UTC 算，週一 03:00 排程的報告會被算成上週。
  - 淡化 75% 時標籤對比不足，改 85%。
- s20 前端 low：實際只有 5 個（原寫 6 個，查不到第 6 個），都已修；上傳報告的「對照省略」用字改由後端決定。
- 手機寬度（窄於 768px）側欄選單預設收起（UC-12 不出現橫向捲軸需要）。

## 2026-12-05 深夜 s20 部署到 Agent37（完成）

- 使用者同意部署。Claude 經 SSH 照第 11 節做（指令從部署文件抽出來執行，22:30 台灣時間）：
  - `-CodeOnly -KeywordsPath` 打包（commit `5050a3d`），`verify_deploy_bundle.py --browser` 399 項全過；上傳後 md5 相同，包內沒有資料庫。舊包改名 `~/mir-update-37b4a59.tar.gz`。
  - 確認沒有蒐集在跑；停止伺服器；備份 `~/mir-db-backups/mir-20261205-143023.db`（integrity ok，reports 1050、activity_log 5359）。
  - 換程式（舊版在 `~/mir-old`，前一個 `~/mir-old` 改名 `mir-old-日期`）；`deploy/` 沒變，`.env` 不用加欄位。
  - 套件裝完（新增 python-pptx、python-docx、python-multipart）；migrate 備份 `mir.before-migrate-20261205-143100.db`，新增 `reports` 的 license_scope、sharepoint_url、upload_status、upload_error、uploaded_at、processing_started_at。
  - 啟動 PID 1096；公開網址 health 200、`/upload` 200、`/api/uploads` 未登入 401；只有 1 個伺服器；server.log 沒有錯誤、沒有 key。
- 70 MB 代理測試（使用者在瀏覽器做）：上傳 70 MB 的 PDF（屬性 Title 含 Confidential，故意設計成整個收下後才拒絕）→ 顯示「文件屬性（Title）標示機密，已拒絕」。代表代理沒有擋 70 MB。伺服器確認：動態紀錄只有「拒絕：標示機密」、沒有檔名；上傳報告 0 篇；沒花 AI 費用。
- 伺服器備份照舊保留：`~/mir-db-backups/`、`~/mir-old`、`~/mir-old-*`、`~/mir-backup-20261129-035103*`。
- 還在等：2026-12-07 週一 03:00 第一次正式排程，跑完看設定頁「最近執行」。

## 2026-12-05 深夜 s20 上傳頁完成

- main = `5bb1dc7`（fast-forward）；文件 `9c66337`；2026-12-05 已 push。全部測試通過（一次只跑一種）：pytest 36 檔 2,330 passed／2 skipped；Vitest 459；`npm audit` 0；build；e2e 60 passed／1 skipped；`verify_deploy_bundle.py --browser` 399 項全過。
- merge 後第一次跑 e2e 找到 3 個問題並修好（`d86c00d`、`5bb1dc7`）：假 AI 相關度改「低」；上傳後品質檢查只更新那一篇（使用者決定）；鎖住的 e2e 改兩處（使用者同意：文件庫接受「自動（Internal Insight）」、四種測試檔不同內容）。細節、情境對照表、已知風險在 `s20_upload_plan.md`「完成紀錄」。
- e2e 不穩定：WebKit 的 `curate-filters`「typing a domain…」偶爾因換頁中斷的請求失敗（s21 舊測試；重跑 5 次全過）。再出現就讓 `collectPageErrors` 忽略 WebKit 的「due to access control checks」中斷訊息。
- 文件已更新（未 commit）：s20 計畫完成紀錄、ROADMAP、CLAUDE.md、DECISIONS、本檔、桌面 `使用步驟.md`。
- 環境：電腦記憶體吃緊時系統會停掉背景 e2e（使用者打遊戲時發生過一次）。worktree 要跑部署包驗證，需要 `.venv`（這次用 junction 指到主目錄 `.venv`）。
- 下一步（都要先問使用者）：
  1. （已完成）commit 文件、push。
  2. （已完成，用虛構 PowerPoint，US$0.025）真實 AI 實測：結果與發現在 `docs/evidence/s20_realtest_20261205.md`；匯出的原文連結改用 SharePoint 連結（已 push）。
  3. （已完成，見上一節）部署 Agent37 與 70 MB 測試。
  4. 之後：UI 深色改版（下一節），或 s24 PWA、s27 驗收、s28、s29、投稿 s30–s33。

## 2026-12-05 UI 深色改版（設計已定大半，還沒寫程式）

- 起因：使用者覺得 UI 太單調，要深色、有設計感。要的感覺（使用者原話）：「低調、克制、不廉價，且自帶獨特氣質與品味」；低飽和（黑白灰、大地色、莫蘭迪色）、極簡、線條俐落、留白。是使用者自己的感受，不是為了評審。
- 討論方式：superpowers brainstorming 的 visual companion，樣張在 `.superpowers/brainstorm/`（已 gitignore）。每一項都是使用者看並排樣張選的。
- 已決定的規範已寫進 CLAUDE.md「UI 設計規範」一節（配色、字體、標籤、按鈕、邊框圓角、次要文字、標題下數字列、不要的東西）。這裡只記過程：
  - 配色選 C（中性墨灰＋鼠尾草綠），不選 A 暖灰陶土、B 冷灰霧藍。
  - 標籤選「淡色塊」，不選「純文字＋圓點」；使用者說原本有外框的標籤「更像 AI 產出的東西」。
  - 用 ui-ux-pro-max skill 做的版本（宋體標題、等寬字標籤、直角、側欄綠線）被否決：「右邊的是ai slop」。使用者選系統黑體＋圓角卡片的版本，打算自己移除 ui-ux-pro-max。
  - 看過兩份別人的 Apple 風格 prompt，Claude 挑可用的部分做樣張，使用者採用：細邊框、同心圓角、內距加大、按鈕中性色、按下回饋、數字等寬。沒採用：純黑底、高飽和藍或橘、毛玻璃、擴散陰影、中文負字距、膠囊形、emoji。
  - 側欄目前頁面的左側綠色細線被否決（「每個ai都這樣搞」），照原本只用底色。
  - 低能見度的灰字被否決（「不要有低能見度的字體 那不是給人看的」），次要文字改亮。
  - 字體：思源宋體太瘦；比較思源宋體 700、昭源宋體、霞鶩文楷、思源黑體，使用者選思源黑體（「D 屌爆了」）。
  - 挑選頁清單：使用者決定用卡片（原話「維持卡片」，指樣張的卡片）。真正的頁面現在是表格（`min-w-[1000px]`），要改成卡片；一畫面篇數會變少、改動較大，使用者已知道。現有四欄（標題、狀態、讀者、決定與分類，含不採用與子資料夾選擇）都要搬進卡片；樣張只畫了一部分，卡片完整排法要再做樣張。
  - 標題下數字列：真正的挑選頁原本沒有這行（是 Claude 樣張編的），使用者決定加。比較膠囊標籤與不加框兩種，選不加框；再比四種強度，選最低調的「3」（和文字一樣大、不上色、只加粗）。
- 還沒決定：
  - 其他頁（即時動態、報告詳細、電子報、設定、登入）還沒看過樣張；預設套同一套規範。
- 實作時要做的事：
  - 顏色寫死在約 25 個元件、約 400 處 Tailwind class（slate、white、red、amber），先整理成主題色（semantic tokens，放 `web/src/index.css` 的 `@theme`）再換。
  - 思源黑體（Noto Sans TC）要放進專案（CSP `font-src 'self'`）；中文字體檔大，要評估子集或只放用到的字重。
  - 數字列要後端給兩個數字（待挑選 = decision undecided；本週新增 = date_field found、date_from 本週一，台灣時間），點了套用現有篩選。
  - 警告、錯誤、「需人工確認」在深色底仍要一眼看得到（硬性規則 8）；所有文字對比至少 4.5:1。
  - 現有 Vitest 與 e2e 有些可能檢查 class 或文字，改完要全部重跑。
- 設計文件已寫好且使用者確認（`docs/superpowers/specs/2026-12-05-ui-dark-redesign-design.md`，第 13 節 5 項全部「可以」）：用主題色做法、只做深色、錯誤與警告顏色先做樣張、藍色主要按鈕改中性、數字列不受目前篩選影響。
- 順序（使用者 2026-12-05）：先把專案功能做完（s20 等），再做 UI 改版；UI 要在 s27 階段驗收與投稿截圖之前完成。實作前先用 superpowers:writing-plans 寫計畫並問使用者。
- 原訂下一步：Claude 寫設計文件 `docs/superpowers/specs/2026-12-05-ui-dark-redesign-design.md` 給使用者確認 → 寫計畫（含時間、會不會花錢）→ 使用者同意才開始寫程式。
- 另外安裝了 diagram-design skill（`~/.claude/skills/diagram-design/`，v2.6.192，MIT），裝前讀過說明與腳本；可用於投稿簡報（s31）的架構圖與流程圖。

## 2026-12-05 深夜 s20 上傳頁：前後端已 merge 進 feat/s20（舊，見第一節）

- `feat/s20` 現在是 `aaa2a9d`（管理用 worktree `.claude/worktrees/mgr-s20`）：前端 `bc9fefe` ＋ 後端 5 輪修正（`b1f4b35` → `2b05729` → `8f0f977` → `2fc2bdc` → `0924192`）。QA 鎖住的測試（基準 `823ecf8`）一個都沒改。
- 第 4 輪：壓縮檔結尾目錄檢查改成看所有候選紀錄、zip64 兩個位置都看、先數 `PK\x01\x02` 筆數；PDF 抽文字改走 `upload_worker.run_isolated`（JSON 回傳、清 key、啟動失敗 503 `worker_unavailable`）。
- 第 5 輪（使用者決定，見 DECISIONS）：XMP 改成整段解碼（UTF-8/16/32、Big5、`&#..;`、CDATA）後只要有機密字眼就拒絕；只收未壓縮或一般 Flate，其他一律拒絕。RD 自己前幾輪寫的 3 個測試預期跟著改（經理同意；不是 QA 鎖的）。
- 已知風險（不修，記進 s20 計畫）：XMP 裡用 XML 註解或標籤把字眼切開（`Confi<!-- -->dential`）會漏查；只有故意造假才會發生。以後動到這段順手補：搜尋前移除註解、PI、標籤，有 `<!DOCTYPE`／`<!ENTITY` 就拒絕。另外：約 170 萬個空段落的 Word 會跑滿 60 秒逾時（期間其他上傳 409）；Windows 子程序沒有記憶體上限；記憶體上限測試只在 Linux 跑（還沒跑過）。
- 前端剩 6 個 low，留到 UI 改版（見下一節）。
- 下一步（依序，一次只跑一種測試）：
  1. 在 `mgr-s20` 跑 pytest，一個檔一個檔（`.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider tests\<檔>`，PYTHONPATH=src；迴圈 `tests/test_*.py`、印每檔最後一行）。
  2. `web`：`npm ci`（如需要）→ `npm test` → `npm run build` → `npm run e2e`。
  3. `scripts\verify_deploy_bundle.py --browser`（要先 commit 乾淨）。
  4. 全過 → merge `feat/s20` 進 main。
  5. 文件：s20 計畫「完成紀錄」與情境對照表、已知風險、API 合約補 503 `worker_unavailable`、`config/upload.toml` 新值；ROADMAP；CLAUDE.md（`upload.py`、`upload_worker.py`、`process_upload.py`、`routes_uploads.py`、`config/upload.toml`、`MIR_FAKE_AI`、新欄位）；桌面 `使用步驟.md`。
  6. 問使用者：push、真檔實測（約 US$0.05）、部署 Agent37（先 `python -m mir.api migrate` 加 `reports.processing_started_at`；部署後用約 70 MB 檔實測代理的大小與逾時，最壞約 2 分鐘）。
- 清理：s20 的 worker worktree（a1708…、adc10…、a29cc…、a7ac5…）merge 進 main 後可刪；s23 的 7 個舊 worktree 還沒確認是否都已 merge，沒動。

## 2026-12-05 晚 s20 上傳頁：審查幾乎完成（舊，見上一節）

- 管理用 worktree：`.claude/worktrees/mgr-s20`（分支 `feat/s20`）。
- 鎖住的測試基準改成 `823ecf8`（經理照 D14 更新兩個舊測試：`test_curate_api.py` 匯出多「來源類型」「授權範圍」兩欄、`test_newsletter.py` 標示改「內部購買，僅限內部使用」）。核對指令：`git diff --diff-filter=MD --name-only 823ecf8 <分支> -- tests web` 要是空的。
- 前端：已 merge 進 `feat/s20`（`bc9fefe`，含審查修正 `6282f47`：清單重試、瀏覽器先檢查檔案、U-08「AI 判斷相關度低」）。複審 0 high／medium；剩 6 個 low 留到 UI 改版一起修（重複錯誤訊息、換檔後舊錯誤沒清、501／503 也出現「確認沒送出」提示、狀態文字 live region、日期今天邊界沒測）。
- 後端：分支 `worktree-agent-a17083124153cbb00`，三輪修正 `b1f4b35` → `2b05729` → `8f0f977`。修了：U-01 文件庫、分段上傳大小上限、壓縮炸彈先查、D10 每週重試失敗上傳（計入花費、每月上限算 error）、卡住的「處理中」自動清、Office／PDF 解析搬到隔離子程序（逾時、Linux 記憶體上限、JSON 回傳、清掉 key 環境變數）、Confidential 屬性壞掉改看原始文字、PDF Purview 標籤與 XMP、壓縮檔先看目錄大小。新測試檔：`test_upload_fixes.py`、`test_upload_hardening.py`、`test_upload_final.py`。第三輪的唯讀資安複審跑中；過了才 merge。
- 部署要記得：新欄位 `reports.processing_started_at` → 伺服器先跑 `python -m mir.api migrate`；Windows 子程序只有逾時沒有記憶體上限；Agent37 代理的上傳大小與逾時不知道，部署後用約 70 MB 的檔實測（最壞約 2 分鐘）。新 503 代碼 `worker_unavailable` 要補進 API 合約。
- 下一步：複審過 → merge 後端進 `feat/s20` → 依序 pytest（一個檔一個檔）→ Vitest → build → e2e → `verify_deploy_bundle.py --browser` → merge main → 更新 s20 計畫完成紀錄、ROADMAP、CLAUDE.md（`upload.py`、`upload_worker.py`、`process_upload.py`、`routes_uploads.py`、`config/upload.toml`、`MIR_FAKE_AI`）、桌面 `使用步驟.md` → 問使用者 push、真檔實測（約 US$0.05）、部署。
- 可以清掉的舊 worktree（s23 的 7 個）還沒確認是否都已 merge，沒動。

## 2026-12-05 s20 上傳頁：實作中（舊，見上一節）

使用者說「可以 開始做」（例子、D1–D17、API 合約都確認）。執行計畫：`C:\Users\acgeddzzz\.claude\plans\idempotent-floating-axolotl-of-23d49d92-a8f8-4ba5-9791-5efa1aba8575.md`。

- main（沒 push）：`ddc58b5` 文件、`771dc4b` 鎖套件版本（python-pptx 1.0.2、python-docx 1.2.0、python-multipart 0.0.34，已裝進 .venv）、之後一個計畫補充（假 AI 只跳過上傳的 501）。
- 分支 `feat/s20`：從 main 開，merge 兩個 QA 分支，**鎖住的測試 commit `4f142da`**。`tests/test_s20_coverage.py` 在 `4f142da` 已通過（U-01～U-39 都有測試）。
  - QA-back（`worktree-agent-a7ac55ab3550b30c4`，`a3535d7`）：pytest 176 個（`tests/test_upload.py`、`test_upload_api.py`、`upload_support.py`、`test_s20_coverage.py`、`WRITE_ROUTES`）。
  - QA-front（`worktree-agent-a29cc545edb74c793`，`154b15d`）：Vitest 32 個、e2e `web/e2e/upload.spec.ts`、`e2e_seed.py` 加 fixtures／purge-uploads、`playwright.config.ts` 加 `MIR_FAKE_AI=1`。
- RD-front 完成（還沒 merge）：分支 `worktree-agent-adc10011dd51c08a2`，commit `5de25c5`，只改 7 個 `web/src` 檔。Vitest 439 全過、build 過；經理已確認 `git diff 4f142da` 測試檔為空。e2e 還沒跑（要後端）。
- RD-back 寫完但沒驗證完（還沒 merge）：分支 `worktree-agent-a17083124153cbb00`，commit `0b81e2e`。新增 `src/mir/upload.py`、`process_upload.py`、`api/routes_uploads.py`、`config/upload.toml`；改 `__main__`、`app.py`、`routes_reports.py`、`db.py`、`export.py`、`llm.py`、`newsletter.py`、`quality.py`。`test_upload_api.py` 150 過；**完整 pytest 因電腦記憶體不足被系統停掉，其他測試檔還沒跑**。worker 說測試檔沒改（經理還沒自己核對）。
- 合併前要修（交給 RD-back，不能改鎖住的測試）：
  1. 大小上限可繞過（自動資安檢查 MEDIUM）：沒有 Content-Length（分段傳送）時 `request.form()` 會整份收完才檢查。改成邊收邊數、超過 75 MiB＋表單餘量就 413；`request.form(max_files=1, max_fields=…)`。
  2. 壓縮炸彈檢查太晚（自動資安檢查 MEDIUM）：`detect_kind`、`check_not_confidential` 先 `z.read()` 才跑 `check_zip_limits`。改成確認是 zip 就先檢查，讀單一項目用有上限的串流、項目太大就拒絕。
  3. D10 漏洞：相關度「低／無關」的上傳摘要失敗後，每週排程不補（摘要只挑高、中）；補做成功後 `upload_status` 仍是 failed。
  4. 給 security-reviewer 看：PDF 屬性檢查在主程序用 pypdf 開檔；python-docx／pptx／openpyxl 的 XML 安全設定；runner 啟動失敗回 500 `start_failed`（沒有測試）。
- 下一步順序：
  1. 記憶體夠時在 RD-back worktree 一個檔一個檔跑 pytest（`.venv\Scripts\python.exe -m pytest -q tests\<檔>`，PYTHONPATH=src）。
  2. 修上面 1–3（RD-back，Sonnet，最多 5 輪）。
  3. 經理核對兩個 RD 分支 `git diff 4f142da -- tests web/e2e web/playwright.config.ts web/src/test 'web/src/**/*.test.*'` 為空。
  4. 唯讀 reviewer（前端、後端各一）＋ security-reviewer（後端、`MIR_FAKE_AI`）；沒有 high／medium 才 merge 進 `feat/s20`。
  5. `feat/s20` 依序跑 pytest → Vitest → build → e2e → `verify_deploy_bundle.py --browser`；過了再 merge 進 main。
  6. 對照表寫進 `s20_upload_plan.md`「完成紀錄」；更新 ROADMAP、CLAUDE.md（新檔、新路由、`MIR_FAKE_AI`、`config/upload.toml`）、桌面 `使用步驟.md`。
  7. 問使用者：push、真檔實測（約 US$0.05）、部署 Agent37。
- 電腦記憶體不足：系統停過完整 pytest 和 UI 樣張伺服器（visual companion，s20 用不到，沒重開）。

## 2026-12-05 s20 上傳頁：6 個決定已定，計畫與例子等使用者確認（已確認，見上一節）

- 使用者回覆 6 個決定（見 DECISIONS 2026-12-05）：支援 Excel；原始檔不留；沒有連結顯示「內部購買（無公開連結）」；必勾「確認不是 Confidential」加程式查檔名與文件屬性；可送 Claude 摘要並填授權範圍；上限 75 MB（Claude 原建議 50 MB）。
- Claude 寫好：`docs/planning/s20_upload_plan.md`（D1–D17 小決定、和規格書不同的兩處、工作分配、估時）、`docs/features/s20_upload.feature`（U-01～U-39）。
- 下一步：使用者看例子和 D1–D17，確認或修改 → Claude 開 QA worker 寫測試（先全部失敗、鎖住）→ RD worker 後端、前端 → reviewer、security-reviewer → 實測與部署前先問。
- 要特別請使用者看的：D3（相關度「低」仍摘要、可進電子報）、D11（只查檔名與文件屬性，不讀內文，因為購買報告頁尾常有 Confidential）、D13（SharePoint 連結只收 sharepoint.com）。

## 2026-12-05 （舊）s20 上傳頁開始前的 6 個問題

- 使用者決定先做 s20，開發方法改用 AI x BDD（寫進 CLAUDE.md「開發方法」一節）：先寫 Gherkin 例子給使用者確認 → QA worker 寫測試（先全部失敗、鎖住）→ RD worker 寫程式直到全過（最多 5 輪）→ reviewer 與 security-reviewer 審過才 merge。
- 和現在做法比的好處：驗收標準由使用者看例子確認；測試由另一個 worker 先寫，寫程式的 worker 不能改；「完成」有客觀標準；情境對測試的對照表可直接當 s27 驗收與投稿證據。限制：前面多花約半天；例子漏掉的情況 AI 也會漏；摘要、電子報品質不適用（用評估集）。
- 開始前要使用者決定 6 件事（Claude 的建議在括號裡；使用者還沒回覆）：
  1. 是否支援 Excel：規格書寫 PDF、PowerPoint、Word、Excel，路線圖只寫前三種（建議支援）。
  2. 原始檔要不要留：硬性規則 3 不留付費原檔（建議只取文字送摘要，原檔馬上刪；原檔由 client 自己放 SharePoint）。
  3. 沒有原文連結：硬性規則 2 要附原文連結，內部購買報告沒有公開網址（建議顯示「內部購買（無公開連結）」，可選填 SharePoint 連結）。
  4. 擋 Confidential：規格書規定 AI 不判斷 Confidential（建議表單必勾「確認不是 Confidential」；程式（不是 AI）檢查檔名與文件屬性，有 Confidential 或「機密」就拒絕，內容不存、不記錄）。
  5. 購買報告送 Claude 摘要：涉及授權範圍（建議可以；上傳時填授權範圍，自動標只限內部、歸 Internal Insight，電子報標「內部購買，勿外流」）。
  6. 檔案大小上限（建議 50 MB；PDF 沿用 300 頁上限）。
- 規格書另外要求：上傳時填報告標題、發布單位、發布日期；來源類型自動標「內部購買」。
- 決定後：Claude 寫 `docs/planning/s20_upload_plan.md` 與 `docs/features/s20_upload.feature` 給使用者確認，確認後才開 worker。估時：例子半天、測試半天到一天、寫程式一到兩天、審查與部署半天。開發不花錢；最後一次真檔實測約 US$0.05（先問）；部署到 Agent37 先問。
- 仍在等：2026-12-07 週一 03:00 第一次正式排程，跑完看設定頁「最近執行」是「成功」還是「已中斷」。

## 2026-12-04 s23 部署到 Agent37（完成）

- 使用者確認 C1–C14 與 8 個小決定（commit `37b4a59`，已 push）。
- 使用者同意部署與小量實測。Claude 經 SSH 照第 11、15 節做（21:50 台灣時間）：
  - `-CodeOnly -KeywordsPath` 打包（commit `37b4a59`），`verify_deploy_bundle.py --browser` 399 項全過；上傳後 md5 相同，包內有 `data/keywords.json`、沒有資料庫。
  - 停止伺服器、備份 `~/mir-db-backups/mir-20261204-135150.db`（integrity ok，reports 1029、activity_log 5150）。
  - 換程式（舊版在 `~/mir-old`），`.env` 加 `MIR_KEYWORDS=~/mir/data/keywords.json`、`MIR_SCHEDULER=true`（在啟動前加，所以不用多重啟一次）。
  - 套件裝完；migrate 備份 `mir.before-migrate-20261204-135227.db`，新增 `app_settings`、`scheduled_runs`、`reports.extract_retries`、`reports.extract_gave_up`。
  - 啟動 PID 865；公開網址 health 200、`/api/settings` 未登入 401。
  - 舊的更新包改名 `~/mir-update-1099be0.tar.gz`。
- 下一步：
  1. 已完成：使用者自己放好 Tavily key（`.env` 有 1 行 `TAVILY_API_KEY`），Claude 重新啟動（PID 925，health 200）。
  2. 已完成：使用者在設定頁「立即執行一次」實測（1 個主題、搜尋上限 5、AI 上限 US$0.5），scheduled_runs #1 狀態 ok（14:45–14:56 UTC）：
     新報告 21 篇、搜尋 3 次、摘要 19 篇（含以前待摘要的，C5）、AI US$0.54（最後一次呼叫超過上限一點，正常）、「達到每次上限，剩下的下次繼續」。
     擷取重試 55 篇舊失敗，仍失敗 51（逾時、DNS、內容太短、PDF 超過 300 頁）；`scheduled_runs.log` 沒有 Traceback。沒有看到「已中斷」。
  3. 已完成：使用者把設定改回正式值並打開排程（伺服器 app_settings：每週一 03:00、P1 預設、每次搜尋 150、每次 US$3、每月 US$10）；
     cron-job.org 已建立（`*/10 2-5 * * 1`，Asia/Taipei，GET `/api/health`，test run 200）。
- 待確認：第一次正式排程（2026-12-07 週一 03:00）跑完後，看設定頁「最近執行」：成功或「已中斷」（沙盒睡著時蒐集會不會被暫停或殺掉）。
- 伺服器備份照舊保留：`~/mir-db-backups/`、`~/mir-old`、`~/mir-old-*`、`~/mir-backup-20261129-035103*`。

## 2026-12-03～04 s23 設定與排程（程式完成，使用者已確認）

- 使用者 2026-12-03 晚上同意整晚做不花錢的部分。沒有花錢的實測、沒有連 Agent37、沒有 push。
- 計畫：`docs/planning/s23_schedule_plan.md`（最後有完成紀錄）。使用者的 5 個決定已記在 DECISIONS。
- 做法：經理 Claude 分配；worker 全用 Sonnet，各自在 worktree；每個 task 都有唯讀 reviewer，沒有 high／medium 才 merge。
- 本機 main 到 `cd8ea85`，各 task 的 merge：
  - K1 關鍵字 JSON `56eb3ca`
  - R1 重試、DNS rebinding、PDF 記憶體上限 `ddb828f`
  - S1 設定表與每月 AI 上限 `4f2cd7f`
  - F1 設定頁 `5f3f250`
  - P1 排程器 `6580689`
  - A1 設定 API 與立即執行 `26f0d4e`
  - E1 e2e 與文件 `cd8ea85`
- 審查：
  - 第一輪 FAIL 的有三個：F1（儲存中改的內容會不見、立即執行的確認會顯示舊上限）、P1（跳過的排程時間點重開後會晚好幾天才跑）、S1 有 medium（到每月上限後每篇各記一筆錯誤）。都修好、再審 PASS。
  - E1 文件有 2 個 medium（重啟不能跳過、更新前要確認沒有蒐集在跑），已修。
- 功能：
  - 選單「設定」：每週排程（預設關，開了是週一 03:00 台灣時間）、主題開關（預設只開 P1）、每次上限、每月 AI 上限、最近執行、立即執行一次。
  - 每月 AI 上限 US$10：篩選、摘要、電子報、英文版都算，在 `llm.py` 呼叫前檢查。超過就停，即時動態和設定頁顯示紅色提示。
  - 排程在 API 程式裡跑，伺服器 `.env` 要 `MIR_SCHEDULER=true` 才開。蒐集是另外的程式。睡醒會補跑最近一次錯過的。
  - 擷取失敗會自動重試，最多 3 次。DNS rebinding 已修。PDF 解析有記憶體上限。
  - 部署包多了 `data/keywords.json`（只有啟用主題、沒有備註）。`set_server_ai_key.py` 可以設 Tavily key。
- 測試（main `cd8ea85`）：pytest 1934 passed、Vitest 407、build、e2e 41+1 skip（Chromium、WebKit）、`verify_deploy_bundle.py --browser` 399 項全過。
- 使用者 2026-12-04 全部確認（DECISIONS 標「使用者 2026-12-04 確認」）：
  - 計畫裡 Claude 的建議 C1–C14。
  - 實作時的 8 個小決定，例如：
    - 碰到每次上限算「成功＋說明」，碰到每月上限算「失敗」。
    - 被跳過的時間點不補跑。
    - 立即執行也要有 AI key。
    - 每月上限設 0 就是完全不用 AI。
  - cron-job.org 叫醒時段：週一 02:00–05:50 台灣時間，每 10 分鐘一次（寫在部署文件 15.5）。
- 下一步（要使用者決定）：
  1. 看計畫和 DECISIONS，確認或修改 C1–C14 和那 8 個小決定。
  2. 決定要不要 push。
  3. 部署到 Agent37：照 `deploy_agent37.md` 第 11 節和新的第 15 節。要先連 Agent37，連之前會先問你。部署時要設 Tavily key、`MIR_SCHEDULER`、cron-job.org。
  4. 第一次在伺服器小量試跑（會花 Tavily 額度和少量 AI 費用，跑之前先問你）。
- 不確定：Agent37 睡著時，正在跑的蒐集是被暫停還是被終止。第一次試跑後看設定頁有沒有「已中斷」。
- worktree 還在 `.claude/worktrees/`（7 個 s23 分支都已 merge），使用者同意後可以清掉。

## 2026-12-02 s22 電子報完成

- 使用者在 Safari 試用伺服器上的電子報：產生四份、修改儲存、複製到郵件、下載 HTML 和 Markdown，回報「都成功了」。s22 完成。
- 下一步：等使用者決定下一個階段；伺服器舊版與備份要不要刪，等使用者說。

## 2026-12-02 「最近的報告」併入「挑選與歸類」（完成，已部署）

- 使用者決定：兩頁重疊，「最近的報告」沒什麼用，合併。
- 做法（worker merge-reports（Sonnet），reviewer 沒有 high／medium，`9f50526`）：
  - 選單拿掉「最近的報告」。舊網址 `/reports?…` 自動轉到 `/curate?…`，篩選條件保留。
  - 報告詳細頁網址 `/reports/:id` 不變，「回上一頁」一律回挑選頁（只接受 `/curate`、`/curate?…`）。
  - 挑選頁每列補上摘要預覽、相關度。找到日期不顯示。
  - 刪 `ReportsPage.tsx`。e2e 拆成 `report-detail.spec.ts`、`curate-filters.spec.ts`。
  - 後端 `/api/reports` 清單路由保留（沒有前端呼叫）。
- 和舊頁的差別：已採用的報告就算是近似重複也照樣顯示（s21 原本的行為，方便改回不採用）。
- 測試：pytest 1617+1 skip、Vitest 359、build、e2e 31+1 skip。
- 部署（使用者說「commit push 然後部署」）：
  - 部署包 `1099be0`，192 個檔案，sha256 `6c627710…bb2c28`，verify 389 項全過。上傳後兩邊 sha256 相同，沒有資料庫。
  - 伺服器上一份更新包改名 `~/mir-update-1ee844d.tar.gz`。
  - 11.2 備份 `~/mir-db-backups/mir-20261202-140105.db`（integrity ok，reports 1029、activity_log 5148）。
  - 11.3：`~/mir-old` 是 `1ee844d` 版，上一份改名 `~/mir-old-20261202-140114`。
  - 11.4：資料庫已是最新，不用升級；啟動 PID 681，只有 1 個伺服器。
  - 檢查：`/api/health`、`/login`、`/curate`、`/reports`、`/reports/1`、`/newsletter` 200；`/.env`、`/docs` 404；`/api/reports`、`/api/curation/reports`、`/api/newsletter` 未登入 401；前端 JS 沒有「最近的報告」；`server.log` 沒有 error；磁碟 26%。
- 使用者 2026-12-02 在 Safari 確認「都成功了」：選單沒有「最近的報告」，挑選頁有摘要預覽和相關度。
- 小事沒做（reviewer low）：
  - `ReportFilterBar` 的 `curate` 參數現在一律是 true，可以清掉。
  - e2e 沒有「未採用的近似重複預設隱藏」的資料。

## 2026-12-02 s22 部署到 Agent37（完成）

- 使用者說「開始部屬 不用問我了 沒人再用」，Claude 經 SSH 照第 11 節做（指令直接從部署文件抽出來執行）。
- 部署包：`dist\mir-update.tar.gz`，sha256 `e07260ca…e767b`，commit `1ee844d`，193 個檔案；`verify_deploy_bundle.py --browser` 389 項全過。上傳後伺服器 sha256 相同，包內沒有 `data/mir.db`。伺服器上一份更新包改名 `~/mir-update-c86e3a7.tar.gz`。
- 11.2 停止後備份：`~/mir-db-backups/mir-20261202-121806.db`（integrity ok，reports 1029、activity_log 5136）。
- 11.3 換好了：`~/mir-old` 是 `c86e3a7` 版；上一份 `~/mir-old`（`2333602` 版）改名 `~/mir-old-20261202-121816`。`.env`（600，有 1 行 `ANTHROPIC_API_KEY`，內容沒看）、`mir.db*`、`auth.db` 搬回。
- 11.4 套件裝完；migrate 新增 `newsletter_drafts`，升級前備份 `~/mir/data/mir.before-migrate-20261202-121855.db`；啟動 PID 519。伺服器 `config/newsletter.toml` 有新的 `*_target_chars`。
- 檢查：公開網址 `/api/health`、`/login`、`/newsletter`、`/curate` 200；`/.env`、`/docs`、`/api/newsletter/` 404；`/api/auth/me`、`/api/reports`、`/api/newsletter`、未登入 `PUT /api/newsletter/sales/generate` 401；只有 1 個伺服器；`server.log` 沒有 error。
- 伺服器上要保留、使用者說可以才刪：`~/mir-old`、`~/mir-old-20261201-124407`、`~/mir-old-20261202-121816`、`~/mir-backup-20261129-035103*`、`~/mir-db-backups/`、`~/mir-update-c86e3a7.tar.gz`、`~/mir-update.tar.gz`、`~/mir-bundle.tar.gz`（磁碟用 22%）。
- 下一步：使用者在 Mac Safari 試一次電子報：採用幾篇 → 產生四份（伺服器 key，約 US$0.3）→ 修改、儲存 → 複製貼到郵件 → 下載 HTML／Markdown。

## 2026-12-02 s22 本機實測（完成）

- 證據：`docs/evidence/s22_newsletter_live/README.md`（三次結果與四份電子報）。`mir.db` 複本（暫存資料夾），採用 10 篇，四份各 5–8 篇。三次共 8+8+7 次 AI 呼叫，花費 US$0.8564（使用者每次都同意）。
- 完成標準：四份角度明顯不同（通過）；只出現採用的報告（通過）；數字檢查有效（第 3 次重寫時 AI 加了 2 個關鍵數據裡沒有的數字，被擋下標「需人工確認」）。
- 字數：第 1 次（上限 80／150）四份都只因稍微超字被標紅；放寬到 100／220 後 AI 跟著寫長。使用者決定「目標和上限分開」：AI 指示寫 why 80、摘要 150，檢查上限 100、220（`71f45a0`，worker Sonnet，reviewer PASS，pytest 1617 passed 1 skipped）。第 3 次業務、主管通過；研發、PM 因 #113（數字密集的 SBOM 報告）摘要超過 220 字和上面 2 個數字被標「需人工確認」。
- reviewer low（沒改）：retry prompt 寫「上限內」，實際給的是目標（比上限嚴，不影響）；伺服器的 `config/newsletter.toml` 要跟程式一起更新，否則啟動時報缺 `why_target_chars`（部署包本來就含 config）。
- worktree 與審查員都已關掉；本機只剩 `main`。
- 下一步（等使用者決定）：commit 實測證據與文件、push；部署到 Agent37（`-CodeOnly` 包 → `verify_deploy_bundle.py --browser` → 第 11 節；連線前先問）。

## 2026-12-01～02 s22 電子報（程式完成；2026-12-02 已實測，見上一節）

- 計畫：`docs/planning/s22_newsletter_plan.md`（使用者 2026-12-01 核准；4 個決定見 DECISIONS）。經理 Claude；worker 全用 Sonnet；每個 task 唯讀 reviewer。
- main 到 `4646e07`（還沒 push）：F1 `8831d67`、`1d60e7f`；F2 `c53f118`、`1c95c52`；B1 `8ac775c`、`83c0998`（merge `032d81d`）；B2 `d5f084e`、`8f22f1b`；B3 `c7215a2`、`21cae32`、`692189b`；E1 `4646e07`。
- 審查：F2 第一輪 FAIL（產生四份時其他分頁的修改會被蓋掉）修後 PASS；B1 第一輪 FAIL（網頁標題、AI 文字可插入 Markdown 連結，自動安全檢查也提出）修後 PASS；其餘 PASS，low 大多已修。
- 功能：選單「電子報」`/newsletter`；程式決定每份放哪幾篇（最多 8 篇），AI 只寫重點、為什麼要看、精簡摘要；數字只准用該篇 `key_numbers`，不通過重寫一次，仍不通過標「需人工確認」；修改存伺服器（衝突 409）；帶格式複製、下載 HTML／Markdown；「未放入」清單列原因。新表 `newsletter_drafts`（伺服器更新時 11.4 的 migrate 會建）。新設定 `config/newsletter.toml`（每 24 小時 US$2）。
- 測試（main `4646e07`）：pytest 1612、Vitest 363、build、e2e 27+1 skip。commit 內容掃描：沒有 key 字樣、沒有 .env／.db／data／output。
- e2e 後端環境變數強制 `ANTHROPIC_API_KEY=""`，e2e 永遠不會呼叫 Claude。
- 沒做（low，不影響使用）：左側選單換頁不提醒沒存的修改（只有關閉／重新整理會提醒）；e2e 沒測 HTML 下載（單元測試有）；一個「產生失敗後分頁恢復可編輯」的測試斷言。
- 2026-12-02：文件已 commit 並 push（`f348166`）；6 個 worktree 和分支已清；本機實測完成（見上一節）。

## 2026-12-01 本機清理

- 使用者同意後清掉 10 個 worktree：`.claude/worktrees/` 底下 6 個（含被鎖住的 `agent-a0c162a4b54aa6b12`）、`../mir-deploy`、`../mir-review`、`../mir-s21`、`../mir-s21-int`。刪之前確認：每個都已併入 main、沒有未 commit 的修改；被忽略的檔只有 `.claude/settings.local.json`。
- 也刪了 19 個已併入 main 的本機分支（`git branch -d`）。現在只剩 `main`，GitHub 上的分支沒動。
- 還在等使用者決定：s22 電子報計畫；伺服器舊版要不要刪（見下方清單）。

## 2026-12-01 s21 五個 low 修正

- 使用者決定先修再部署。worker `s21-low-back`（後端，`f243f8c`）、`s21-low-front`（前端，`850de45`、`a7c2c4d`），都用 Sonnet；唯讀 reviewer 兩輪 PASS。merge `c06d270`。
- 後端：存檔先拿寫入鎖（`session.connection()`）才取時間；挑選狀態 `updated_at` 改到毫秒（`iso_utc(..., timespec="milliseconds")`），其他時間欄位不變。
- 前端：背景重抓 15 秒逾時、存檔與確認 30 秒逾時（舊版 Safari 不支援中止原因也會停）；存檔中按下一頁先重抓同一頁；回應遺失的存檔即使列已離開也會確認；重複的失敗提示換新編號並移到最後。
- main 測試：pytest 1463、Vitest 314、build、e2e 19+1 skip。
- 沒修（記在 ROADMAP「上線前加固」）：列已離開且存檔回應與確認都失敗時，清單不重抓；一個分頁測試用固定 60 ms 等待。
- 部署包：`dist\mir-update.tar.gz`，419,571 bytes，sha256 `233b8290b46e83aadc0bc0888da70ceefd2fc4390f0d88f838879d31bd5cc44d`，commit `c86e3a7`，173 個檔案；`verify_deploy_bundle.py --browser` 389 項全過。（這次覆蓋了 `2333602` 那份更新包；伺服器上 `~/mir-old` 就是 `2333602` 版。）
- **伺服器已更新到 `c86e3a7`（2026-12-01 20:43 台灣時間，使用者同意後 Claude 經 SSH 照第 11 節做）**：
  - 上傳後伺服器 sha256 相同，包內沒有 `data/mir.db`。
  - 11.2 停止後備份：`~/mir-db-backups/mir-20261201-124338.db`（integrity ok，reports 1029、activity_log 5124）。
  - 11.3 換好了：`~/mir-old` 是 `2333602` 版；上一份 `~/mir-old`（`acd3478` 版）改名 `~/mir-old-20261201-124407`。`.env`、`mir.db*`、`auth.db` 搬回。
  - 11.4 套件裝完；migrate「已經是最新」；啟動 PID 308。
  - 檢查：公開網址 `/api/health` 200、`/login` 200、`/curate` 200、`/.env` 404、`/docs` 404、`/api/auth/me`、`/api/reports`、`/api/curation/reports`、`/api/curation/export` 401、未登入 `PUT /decision` 401；只有 1 個伺服器；`server.log` 沒有 error。
- 伺服器 AI key：使用者自己照第 14.2 節放好（`.env` 有 1 行 `ANTHROPIC_API_KEY`，內容沒經過 Claude）；使用者要求後 Claude 經 SSH 重新啟動（停止後 `post-restart.sh`，PID 375，只有 1 個伺服器，公開網址 health 200、login 200、me 401）。14.3、14.4 原本指向不存在的「1.4」，已改正（`c89b4dd`）。
- 使用者實測（2026-12-01）：伺服器上「挑選與歸類」與「產生英文版」都正常（使用者回報 working）。
- 下一步（等使用者決定）：
  1. s22 電子報（大功能，先寫計畫給使用者確認）。
  2. 伺服器舊版要不要刪：`~/mir-old`、`~/mir-old-20261201-124407`、`~/mir-backup-20261129-035103*`。
  3. 本機舊的 worker worktree 要不要清：`mir-s21-int`、`mir-deploy`、`mir-review`、`mir-s21`、`.claude/worktrees/` 底下的（含這次被鎖住的 `agent-a0c162a4b54aa6b12`）。
- 伺服器上要保留、使用者說可以才刪：`~/mir-old`、`~/mir-old-20261201-124407`、`~/mir-backup-20261129-035103*`、`~/mir-db-backups/`、`~/mir-update.tar.gz`、`~/mir-bundle.tar.gz`。

## 2026-11-30 s21 前端（完成，還沒部署）

- 計畫與完成紀錄：`docs/planning/s21_frontend_plan.md`（第 9 節使用者決定全部照建議；最後的「完成紀錄」）。
- 團隊：經理 Claude；worker 用 Sonnet（使用者要求）；每個檢查點唯讀 reviewer。main 到 `06d6862`，文件到 `179c7a5`，已 push（2026-11-30）。
- 功能：選單「挑選與歸類」`/curate`（篩選加決定、文件庫；讀者分數；採用／不採用／未決定與分類下拉按了就存；不符篩選的列淡化留著）；「匯出已採用的 N 篇（zip）」；報告詳細頁「挑選與歸類」區與修改紀錄；全站存檔失敗提示。
- 測試：Vitest 297、build、e2e 19+1 skip（含下載 zip 檢查結構）、pytest 1457+1 skip。
- 剩下 5 個 low 記在 ROADMAP「上線前加固」，等使用者決定要不要修。
- 整合用的 worktree `C:/Users/acgeddzzz/Documents/mir-s21-int`（分支 `feat/s21-front-int`）和 `.claude/worktrees/` 底下 worker 的 worktree 還在，確認不用後可以清掉。
- 使用者 2026-11-30 說「先不要做任何事」：push 完就停。下次開始先問使用者，不要自己動手。
- 等使用者決定的事：
  1. 要不要修 s21 剩下的 5 個 low（建議等 client 試用後再說）。
  2. 要不要部署 s21：做 `-CodeOnly` 更新包 → `verify_deploy_bundle.py --browser` → 第 11 節更新（連 Agent37 前要問）。
  3. 使用者自己放伺服器 AI key（`set_server_ai_key.py`，第 14 節），英文摘要才能用。
  4. 之後 s22 電子報（大功能，先寫計畫給使用者確認）。
  5. 伺服器舊版備份（`~/mir-old`、`~/mir-backup-20261129-*`）和本機的 worker worktree 要不要清。

## 2026-11-30 s17 篩選時間差、摘要中英文切換

- s17 篩選時間差（`fb0c173`，已 push）：`BrowserRouter useTransitions={false}`；新 e2e「網域框打字後馬上點勾選框」修前 6/6 失敗、修後 10/10；reviewer 沒有阻擋。
- 摘要中英文切換（使用者新增的需求，決定見 DECISIONS 2026-11-30）：
  - 後端：`src/mir/summarize_en.py`、`src/mir/api/routes_english.py`（`PUT /api/reports/{id}/english`，body `{}`，寫入規則同 s21）；新欄位 `summary_en`、`key_points_en`、`readers_en`、`summary_en_check`、`summary_en_check_note`、`summary_en_prompt_version`、`summary_en_at`（伺服器更新時第 11.4 節的 migrate 會補）；prompt `summarize_en_v1*.md`；設定 `config/summarize.toml` `[english]`（每 24 小時 US$1）。詳細頁多 `english`、`english_available`。
  - 錯誤碼：沒有中文摘要 409、另一篇產生中 409、超過上限 429、伺服器沒有 key 501（不用 503，前端 503 一律顯示「系統忙碌」）、AI 失敗 502。拒絕也寫動態紀錄 `summarize_en_result`。
  - AI 呼叫：逾時 120 秒、SDK 最多重試 1 次（`llm.call_sonnet` 新增 timeout、max_retries 參數）；第一次呼叫後已達上限就不重寫，標需人工確認。
  - 前端：報告詳細頁「中文／English」切換（網址 `?lang=en`）、「產生英文版」按鈕、需人工確認紅字；英文版沒有自己的數字對照表（表格依中文摘要）。
  - `scripts/set_server_ai_key.py`：使用者自己跑，key 隱藏輸入、經 SSH stdin 寫進伺服器 `~/mir/.env`（600），輸出遮蔽；部署文件第 14 節。
  - 測試：pytest 1453、Vitest 99、build、e2e 13+1 skip。reviewer：沒有阻擋；已修 High 1（逾時）、Medium 2–5、Low 7–10。沒做：Medium 6 的數字文字（three、double）不檢查（寫在模組說明）；Low 11 英文版需人工確認後沒有「重新產生」按鈕；Low 12 備援模型價格沿用 Sonnet（原本就這樣）。
  - 本機開發按「產生英文版」會用自己電腦 `.env` 的 key，真的花錢（每篇約 US$0.03）。
- 已 push `2333602`。更新用部署包（還沒上伺服器）：`dist\mir-update.tar.gz`，356,527 bytes，sha256 `d31ae8f9b19af32796ac1c949fab00634e6a857c81e5bacadfccc2934aa9bb01`，commit `2333602`；`verify_deploy_bundle.py --browser` 389 項全過。伺服器目前那版的包改名成 `dist\mir-bundle-acd3478-deployed.tar.gz`（退回用）。
- **伺服器已更新到 `2333602`（2026-11-30 21:06 台灣時間，使用者同意後 Claude 經 SSH 照第 11 節做，第一次實測更新流程）**：
  - 上傳 `mir-update.tar.gz`，伺服器 sha256 相同（`d31ae8f9…bb01`），包內沒有 `data/mir.db`，163 個檔案。
  - 11.2 停止後備份：`~/mir-db-backups/mir-20261130-130529.db`（integrity ok，reports 1029、activity_log 5118）。
  - 11.3「換好了」：舊版在 `~/mir-old`（退回用），`.env`、`mir.db*`、`auth.db` 搬回新版。
  - 11.4 套件裝完；migrate 新增 7 個 `summary_en*` 欄位，升級前備份 `~/mir/data/mir.before-migrate-20261130-130600.db`；啟動 PID 170。
  - 檢查：本機 200/200/404/404/404/401；公開網址 `/api/health` 200、`/login` 200、`/.env` 404、`/docs` 404、`/api/auth/me` 401、`/api/reports` 401、未登入 `PUT /english` 401；只有 1 個伺服器。
  - 伺服器 `.env` 還沒有 `ANTHROPIC_API_KEY`（按「產生英文版」會顯示沒有設定 key，其他功能正常）。
  - 第 11 節流程照文件跑沒有問題，文件不用改。
- 下一步：
  1. 使用者：Anthropic 開 `mir-server` workspace（月上限 US$10）與專用 key → 自己跑 `scripts\set_server_ai_key.py`（第 14.2 節）→ Safari 試按一篇 English，順便確認報告、挑選頁正常。
  2. s21 前端（挑選、歸類、匯出頁）：大功能，先寫做法給使用者確認再動手 → 之後 s22 電子報。
- 伺服器上要保留、使用者說可以才刪：`~/mir-backup-20261129-035103*`（3 項）、`~/mir-old`（`acd3478` 版）、`~/mir-update.tar.gz`、`~/mir-bundle.tar.gz`、`~/mir-db-backups/`。
- 使用者 2026-11-30 在 CLAUDE.md「怎麼跟使用者溝通」加了一項：大工作先說明（哪幾件、多久、花不花錢）等確認；同意後 Claude 當經理開 worker（各自 worktree、一件事一個、最多 3 個），每個檢查點唯讀 reviewer，進度寫 ROADMAP；花錢實測和連 Agent37 要經理先問使用者。已隨 `2333602` 進 Git。

## 2026-11-29 首次上線 Agent37（完成，2026-11-30 驗收全過）

- 執行個體 `8i5z93vsk3`（mir-newsletter），公開網址 `https://8e9895a4cc49131adb31.agent37.app`（`http://` 會 301 轉到 https）。部署包 sha256 `2b813ba9…7f52`（commit `59a4204`）上傳後在伺服器比對相同，解壓到 `/home/node/mir`。
- 連線方式：Claude 用 `ssh root@8i5z93vsk3.agent37.app`（`~/.ssh/config` 的 agent37 ProxyCommand，要 `AGENT37_API_KEY` 環境變數，從 `.env` 讀、不印出），再 `su - node`。node 不能直接 SSH。第一次連線被拒，API 重開執行個體後才生效。
- Python：系統是 3.11，用 `uv` 裝 3.14.9 建 `.venv`（部署文件第 4、11.4 節已改成 uv 的 3.14）。
- 登入三行：第一次嘗試時使用者把三行貼進聊天，那組作廢（從沒寫進伺服器）。改用一次性小程式（scratchpad `set_server_login.py`，使用者在自己的 PowerShell 跑）產生新的三行，經 SSH stdin 送給伺服器 `~/mir/set-login.sh`、`~/mir/set_login.py` 寫入 `.env`（600），內容不顯示。伺服器指令紀錄確認沒有雜湊或 pepper。
- 已通過：第 6 節（本機與公開網址都是 200/200/404/404/404/401）、7.1（連跑兩次同一 PID、只有 1 個伺服器）、9.1（自己的網址 401、別人的 403）、重開機測試（`~/.agent37/hooks/post-restart.sh` 呼叫 `~/mir/post-restart.sh`，重開後 10 秒內自動啟動，`boot-hook.log` 有成功紀錄）。
- 代理實測（暫停伺服器、用臨時程式印標頭）：連線全部來自 `10.90.0.1`；`Host` 被改成內部的 `10.90.0.101:8000`，沒有 `X-Forwarded-Host`（所以 `MIR_ALLOWED_ORIGINS` 必須填）；代理**不設** `X-Forwarded-For`，使用者自己帶的會原樣傳進來；`X-Real-IP`、`CF-Connecting-IP` 由代理覆蓋成真實 IP（前面是 Cloudflare）。
- 伺服器上 `TRUSTED_PROXIES` 目前留空（所有人共用 `10.90.0.1` 的登入失敗次數；舊程式只看 `X-Forwarded-For`，填了反而能被假造，所以不能填）。
- 使用者決定（2026-11-29）：程式改讀可信代理的 `X-Real-IP`。分支 `feat/real-ip-proxy`（已 merge 進 main，見下方）：`client_ip()` 只在連線來自 `TRUSTED_PROXIES`（環境變數，IP 或網段，預設空）時讀 `X-Real-IP`，`X-Forwarded-For` 一律不讀；缺、重複、格式不對、帶 zone id 就用代理 IP；`MIR_DEBUG_LOGIN_IP=true` 時登入失敗印出計數用的 IP（不印帳密）。部署文件：第 4、11.4 節改用 `uv` 的 Python 3.14；第 7 節寫 Agent37 開機檔；第 9 節 9-A 到 9-E 使用者操作的驗收（先留空、帶假標頭、判讀表、通過才設）；新增 10.3 睡眠與重開機測試（使用者操作，記等待時間）。reviewer 審查：沒有阻擋問題，已修 M1（IPv6 的「我的 IP」）、M2、L2（zone id）、L4（看新增的那一行）；L3（`::ffff:` 形式的代理位址會不被信任，失敗時是安全的一方）沒改。
- `X-Forwarded-Host`：使用者決定程式完全不讀（`acd3478`），來源檢查只靠 `Host` 和 `MIR_ALLOWED_ORIGINS`；測試確認假的 `X-Forwarded-Host` 不影響登入、登出、寫入。第二次 reviewer 審查（X-Real-IP 與 X-Forwarded-Host）：沒有阻擋，沒有 critical/high/medium；Low 1（舊計畫文件描述舊做法）已加註取代。
- 部署包（2026-11-29，**目前伺服器上的版本**）：`dist\mir-bundle.tar.gz`，6,935,697 bytes，sha256 `03da7db80a0810ac27a1b0a34df12d1a649213d3b5383d5dd275c77a8376892d`，commit `acd3478`。資料庫照舊流程（backup API 複製 → migrate → 遮蔽 18 篇，逐欄比對只改這 18 篇）。驗證：pytest 1410、Vitest 93、e2e 9+1 skip、`verify_deploy_bundle.py --browser` 389 項；包內 .env 範本沒有 ANTHROPIC、TAVILY 或 Stripe 正式 key 開頭的字樣。正式 `mir.db` 沒變；暫存資料庫已刪。`dist\mir-bundle-59a4204-deployed.tar.gz` 是上一版（已不在伺服器上跑）。
- 伺服器重裝（2026-11-29 11:51 台灣時間，Claude 照首次上線流程）：舊的整個 `~/mir` 改名 `~/mir-backup-20261129-035103`（含舊 `.env`、資料庫），舊包 `…035103.bundle.tar.gz`、開機檔備份 `…035103.boot-hook.post-restart.sh`。新 `.env` 從範本建立，登入三行在伺服器上從舊 `.env` 複製（使用者先前自己產生的那組，內容沒顯示、沒經過 Claude），`MIR_ALLOWED_ORIGINS` 填公開網址，`TRUSTED_PROXIES` 空、`MIR_DEBUG_LOGIN_IP=false`，沒有 key 字樣。自檢：本機與公開網址 `/api/health` 200、`/login` 200、`/api/auth/me` 401、`/api/reports` 401、`/.env`、`/docs` 404；連跑兩次同一 PID、只有 1 個伺服器。新的 `auth.db` 是空的（以前的登入狀態都失效）。解壓時 umask 077，所以檔案權限是 `-rwx------`（只有 node 能讀，不影響執行）。執行個體當時是 sleeping，用 API `start` 叫醒。
- merge（2026-11-29 下午，使用者要求）：`feat/real-ip-proxy` fast-forward 進 main，merge 後 main 是 `d80927a`（確認含 `acd3478`），已 push。main 上重跑：pytest 1410、Vitest 93、build、e2e 9+1 skip、`verify_deploy_bundle.py --browser` 389 項，全過。
- 版本對照：伺服器跑 `acd3478`；main 是 `d80927a`，加上記這段的文件 commit。兩者差異只有文件（`acd3478..d80927a` 改 `STATUS.md`、`deploy_agent37.md`、兩份舊計畫的「已被取代」註記），程式、測試、`deploy/` 都一樣，所以伺服器不用更新。
- 伺服器上的舊版備份（`~/mir-backup-20261129-035103*` 三項）保留，使用者說可以才刪。
- 以後要連 Agent37（API 或 SSH）之前先問使用者，不能因為 `.env` 有 key 就自己用。
- 第 9 節 9-A 到 9-E（X-Real-IP 偽造測試，2026-11-29 使用者操作）通過：`TRUSTED_PROXIES` 留空時計數用代理 IP `10.90.0.1`；設成 `10.90.0.1` 後計數用使用者真實 IP，假的 `X-Forwarded-For` 不影響。伺服器現在 `TRUSTED_PROXIES=10.90.0.1`、`MIR_DEBUG_LOGIN_IP=false`（重開後 debug 提示 0 筆）。
- 第 10.3 節睡眠與重開機（2026-11-30 使用者用桌面 `b_test.ps1` 跑，結果由 `collect_results.ps1` 收集）通過：
  - 實例設定 `auto_sleep=True`、`idle_timeout_seconds=900`（閒置 15 分鐘睡）。閒置 20 分鐘後狀態 sleeping；第一次請求 1 秒回 HTTP 200。睡眠後伺服器程序沒有重開（同一 PID 20、uptime 1 天、`server.log` 沒有新的 start），像是暫停後繼續。
  - 重新啟動（API）：送出後 7 秒 HTTP 200，60 秒後再測 1 秒；`server.log` 新增 2026-11-30T11:48:15Z start，開機檔有新的成功紀錄，只有 1 個伺服器。
  - 之前看到「一直 running 不睡」，推測是有分頁或 SSH 連著（沒有驗證）；這次測試時連線數 0，有睡著。
- 第 10 節 Mac Safari 驗收（新手文件 C 段 16 項，使用者自己在 Mac Safari 做）全部通過，第 12 項 `deploy_check` 有出現。之後使用者已當面把帳密告訴 client（照原決定：驗收後才告知）。**s26 完成（2026-11-30）。** 第 11 節更新流程留到下次改程式時實測。
- 下一步（使用者 2026-11-30 核准，Claude 自己 commit、push）：s17 篩選時間差 → 摘要中英文切換（新需求）→ s21 前端 → s22 電子報。伺服器舊版備份還沒刪（刪除前再跟使用者確認一次）。
- 新手版逐步文件 `docs/planning/deploy_walkthrough_beginner.md`（2026-11-29，未 commit）：A 偽造測試、B 睡眠與重開機、C 可轉給 client 的 Safari 清單；指令都填好實際值，不確定處標【不確定】。待使用者決定：client 自己驗收的話，帳密要在驗收前親口告知（和原本「驗收後才告知」的順序不同）。
- 下一步（Claude，伺服器驗收完成後才做）：把 `set_server_login.py`、`set-login.sh` 放進專案（例如 `scripts/`）。要求：密碼只由使用者在自己電腦輸入或產生，不顯示、不寫進檔案或紀錄；加測試；reviewer 審；不加進部署包 key 掃描的例外。

## 2026-11-28 團隊作業（完成，已 push）

經理（Claude）只分配、審查、merge；teammate deploy、s21-backend（Sonnet）各在 worktree 工作；reviewer 每個檢查點開一次、唯讀。進度表：`docs/planning/ROADMAP.md`；決定：`docs/memory/DECISIONS.md` 2026-11-28 各列。

- main 上的 merge：`81d3788` feat/deploy；`a8c2710` feat/s21-backend；`cf51ff1` /api/ 斜線 404；`055ad4c` fix/pre-deploy（登入登出 Origin 檢查與 MIR_ALLOWED_ORIGINS、數字整段截短、所有編號上限 422、每篇原文衍生文字上限 min(全文 30%, 2,000 字) 含 AI 引用句與檢查備註、超過 50 字的 number 不輸出、前端灰字「對照省略」、AI 引用句找不到時改搜數字）；`4de7c97` e2e 等畫面更新（只改測試）；`db48fa6` feat/deploy-migrate（打包前對資料庫副本 migrate、伺服器更新防呆、Safari 驗收項）。三輪審查都通過。
- 最終 main 測試：pytest 1393 通過；Vitest 93；build 成功；e2e 9 通過、1 略過（設計上只在 Chromium 跑）；部署包驗證 389 項全過。正式 `mir.db`（2026-11-25 18:57）、`data/auth.db`（2026-11-27 21:55）修改時間沒變。
- 首次上線部署包（2026-11-28 晚上）：`dist/mir-bundle.tar.gz`（不進 Git），6,934,675 bytes，sha256 `a6dfbea82b006241fa6504149dcb5206de01bebfd077329bbc061230fdc542df`，commit `fe8708f`。資料庫來源：正式 `mir.db` 用 backup API 複製到暫存、對副本 migrate，副本上把 18 篇 tavily.com 全文的 Tavily 範例佔位字串（`tvly-` 接 `YOUR_API_KEY`）改成「（API key 範例已移除）」再 VACUUM（逐欄比對只改這 18 篇的這個字串，詳細頁結果不變）。打包檢查：141 個檔案、像 key 的字串 0（含資料庫各欄位）、開頭字樣只在 `db.py:93-94`；資料庫含 s21 兩個表、1029 篇、integrity ok。`verify_deploy_bundle.py --browser`（假資料、全新 venv、隨機帳密）389 項全過。main 測試：pytest 1393、Vitest 93、build、e2e 9+1 skip。正式 `mir.db`、`auth.db` 修改時間沒變。
- **部署包已重做（2026-11-28 20:45，以這份為準，上面那份 sha256 作廢）**：舊的 `dist\mir-bundle.tar.gz` 不見了（電腦上和資源回收筒都找不到，原因不明），照同樣步驟重做：正式 `mir.db` 用 backup API 複製到暫存 → `python -m mir.api migrate` 副本 → 遮蔽 18 篇佔位字串（逐欄比對：1029 篇只改這 18 篇的這個字串、其他表一致、詳細頁結果不變）→ `make_deploy_bundle.ps1` → `verify_deploy_bundle.py --browser` 389 項全過。新包：`dist\mir-bundle.tar.gz`，6,934,631 bytes，sha256 `2b813ba9abdc3ddab3f0cc2cef8fb06ca9bfbe6357afa073112dc4cd22257f52`，commit `59a4204`（程式和 `fe8708f` 相同，之後只改文件），141 個檔案、像 key 的字串 0。正式 `mir.db`、`auth.db` 修改時間沒變；暫存資料庫已刪。遮蔽與比對用的暫用腳本留在 `output/first-launch-mask/`（不進 Git；`mask_placeholder.py` 第 3 行只准路徑含 scratchpad，換位置要改）。上傳時直接從 `dist\` 選，不要先移走。
- 下一步（使用者）：照 `docs/planning/deploy_agent37.md` 首次上線（只設 client 一個帳號，`hash-password` 在自己的 PowerShell 跑）；第 10 節驗收清單在 Mac Safari 逐項做，有問題截圖回報。
- 已決定：密碼在驗收全過後由使用者親口告訴 client；GitHub 儲存庫使用者已確認是 Private（2026-11-28）。
- 待辦：ROADMAP「上線前加固」s17 篩選時間差（V2 前）；資安待辦各列（DNS rebinding 跟 s20、client_ip、AI 文字不計上限、單位比對等）；s21 前端未排。
- 桌面工具：`start-backend.ps1` 啟動前對 `%TEMP%\mir-dev.db` 跑 migrate，`使用步驟.md` 已補說明（不進 Git）。

## 現在在哪個階段

**階段 2：s23 設定與排程已部署（2026-12-04，伺服器跑 `37b4a59`，實測成功，每週排程已開）。** 已完成：s16 後端 API、s17 前端、s21 挑選與歸類、s22 電子報、s26 部署到 Agent37、s23 設定與排程（已部署）。還沒做：s20 上傳頁（DNS rebinding 已在 s23 修好）、s24 PWA、s27 階段 2 驗收。階段 1 驗收完成（2026-11-25），證據在 `docs/evidence/stage1_spotcheck_20261125.md`。

## 2026-11-27 s17 前端（不呼叫 Claude、Tavily；後端沒改）

- 計畫與使用者決定：`docs/planning/stage2_frontend_plan.md`（「已決定」一節、最後的「完成紀錄」）。程式在 `web/`。
- 頁面：登入、即時動態（SSE、錯誤紅色、花費、選擇執行、只看錯誤、最多 500 筆＋載入更早的紀錄）、最近的報告（篩選都在網址；預設高、中；預設隱藏排除、近似重複、內容不足）、報告詳細（警示區、原文連結新分頁、讀者、數字對照與醒目標示）。上傳、挑選與歸類、電子報、設定在選單上是灰色「尚未開放」。
- 登入：任何 API 回 401 就回登入頁並記住原頁面；登出回 `/login`。
- 套件：React 19.3.1、react-router 8.5.3、Vite 8.4.0、TypeScript 7.0.2、Tailwind 4.3.5、Vitest 5.1.2、Playwright 1.65.1 等，全部鎖確切版本，`package-lock.json` 已 commit；`npm audit` 0 個問題。
- 測試：Vitest 91 個全部通過；Playwright 5 個通過（Chromium 3、WebKit 2；即時動態測試只跑 Chromium），連跑 3 次都通過；pytest 515 個通過；正式 `mir.db` 修改時間沒變。
- 實測（真實資料複本、暫時隨機帳號）：`relevance=高` 共 103 篇；#16 數字對照 14 個；即時動態經 Vite 代理每秒一筆。
- 和計畫不同（詳見計畫「完成紀錄」）：即時動態加每 20 秒 `/api/health` 健康檢查（實測後端停掉時經過代理不會斷線、會漏紀錄）；勾選框加 `key`、`autoComplete="off"`（Chromium 畫面與網址不一致）。
- 桌面工具：新增 `3 啟動前端.bat`、`start-frontend.ps1`；`start-backend.ps1` 拿掉 Console 登入指令；`使用步驟.md` 改寫（登入頁、畫面說明）。
- 自動資安檢查：F5 commit（`68b39ff`）的檢查因服務忙碌（HTTP 429）沒跑完，紀錄在 `C:\Users\acgeddzzz\.claude\security\log.txt`。
- 使用者手動驗收通過（2026-11-27）：用桌面「1 啟動後端.bat」「3 啟動前端.bat」啟動，登入 → 即時動態「已連線」→ 報告清單篩選（網址跟著變、重新整理保留）→ 報告詳細（警示區、數字對照）。
- 已 push 到 `72add4e`（F1 `9697319`、F2 `e077c63`、F3 `78f4663`、F4 `1eb69ae`、F5 `68b39ff`、F6 `72add4e`）。

## 2026-11-25 s16 後端 API（不呼叫 Claude、Tavily）

- 計畫：`docs/planning/stage2_backend_plan.md`（第 9 節使用者的 9 個決定、第 10 節 4 項補充）。程式在 `src/mir/api/`，測試在 `tests/test_api.py`。
- A1 骨架：FastAPI 0.165.0、uvicorn 0.54.0；`requirements.txt` 全部套件（含間接依賴）鎖版本；`python -m mir api` 在 127.0.0.1:8000；`/api/health`。
- A2 登入：scrypt 密碼雜湊、`python -m mir.api hash-password`；登入狀態在 `data/auth.db`（token 只存 HMAC 雜湊）；cookie HttpOnly、SameSite=Strict、Secure 由 `COOKIE_SECURE` 決定；閒置 12 小時、最長 7 天；同一 IP 15 分鐘 5 次鎖 15 分鐘、全部 IP 一小時 50 次後每次延遲 2 秒；`TRUSTED_PROXIES` 才信任 X-Forwarded-For；`/docs` 要登入，`DOCS_ENABLED=false` 完全關閉；沒設帳號 API 不啟動。
- 資安檢查後加強：同一 IP 的登入一次處理一個（避免同時送出繞過上限）；IPv6 以 /64 計。
- A3 報告：清單（主題、來源、相關度、主要讀者、類別、日期、已摘要、`include_hidden`、分頁）、篩選選項、詳細。詳細不回傳全文，但 `number_evidence` 列出摘要、重點、讀者理由裡每個資料型數字和原文句子（和人工抽查清單同一套規則）。
- A4 動態紀錄：清單、最近 20 次執行、SSE 即時推送（每秒輪詢、Last-Event-ID 續傳、15 秒 keepalive、最多 5 條連線、登出後送 logout 事件）。開發用 `python -m mir.api fake-activity`（只寫 `MIR_DB_PATH` 複本，拒絕正式 mir.db 與快照）。
- A5 資安收尾：各種路徑嘗試（.env、*.db、output/、uploads/、../ 編碼）都 404/422 且內容不含秘密；500 錯誤不含 SQL、路徑、堆疊並寫進動態紀錄；README、CLAUDE.md 加啟動方式。
- 實測（用資料庫複本，不寫正式 mir.db）：`/api/reports?relevance=高` 回 103 篇；報告 #16 詳細有 14 個數字對照、沒有全文；`fake-activity` 10 筆每秒一筆從 SSE 收到。
- 測試：新增 125 個（`tests/test_api.py`），全部 515 個通過；全新虛擬環境照 requirements.txt 安裝後全部通過。
- mir.db 結構沒改；全程沒有呼叫 Claude、Tavily。
- 已 push（到 `cfa8a71`）。commit：計畫 `3dbbca3`、A1 `7c5240c`、A2 `7db37b9`、資安修正 `268f8f4`、A3 `6b7bf63`、A4 `0fac792`、測試修正 `f4617ec`、A5 `cfa8a71`。
- 注意：`0fac792` 的測試裡有一串假的 key 字串（`sk-ant-api03-ABC…`，不是真的），`f4617ec` 已改成執行時組出來；歷史紀錄裡還在，不影響安全。已確認真正的 `.env` key 沒進任何 commit。
- 自動資安檢查：A2 找到 2 個問題已修（`268f8f4`）；之後的 commit 檢查因服務忙碌（HTTP 429）沒跑完，紀錄在 `C:\Users\acgeddzzz\.claude\security\log.txt`。
- 使用者已實際登入、看過 /docs、報告、SSE（2026-11-26）。

## 2026-11-26 桌面啟動工具（不進 Git）

- 桌面資料夾 `C:\Users\acgeddzzz\Desktop\MIR後端工具\`：
  - `1 啟動後端.bat`：複製測試資料庫到 `%TEMP%\mir-dev.db`（已存在就沿用）、設 `PYTHONPATH`、`MIR_DB_PATH`、把登入指令（帳號已填、密碼留空）放剪貼簿、4 秒後開瀏覽器、啟動 8000 埠。
  - `2 測試即時動態.bat`：對 `%TEMP%\mir-dev.db` 跑 `fake-activity`。
  - `產生帳號密碼.bat`：跑 `hash-password`；`.env` 沒有 `COOKIE_SECURE` 時補一行 `COOKIE_SECURE=false`；打開記事本讓使用者貼上。
  - `使用步驟.txt`：完整步驟、網址、常見問題。
  - `.bat` 呼叫同資料夾的 `start-backend.ps1`、`fake-activity.ps1`、`make-password.ps1`（UTF-8 含 BOM，Windows PowerShell 5.1 才不會讀錯中文）。
- 專案路徑寫死在三個 `.ps1` 的 `$Project`；專案搬家要改。
- 測過：三個 ps1 語法檢查通過；啟動流程用複本在 8001 埠實測 `/api/health` 正常。`2 測試即時動態.bat` 沒實跑（指令與已測過的 `fake-activity` 相同）。

## 2026-11-25 階段 1 收尾（不呼叫 API、不搜尋）

- 數字整段比對：4-1、62443-4-1 這類編號是一個整體，「1」「4」不會配進去；數字之間的長破折號視為「-」；編號可配尾段（4-1）、3 位數以上標準號（62443）、尾端年份。品質檢查重跑：和改版前比沒有報告狀態改變（第一版曾讓 #190、#197、#530 變需人工確認，調整後恢復，見 DECISIONS）。
- 人工清單（`python -m mir review --manual`）列出所有欄位的資料型數字，AI 沒列出引用的標註並由程式找原句。
- 填好的清單改名 `output/manual_spotcheck_filled_20261125.md`，並複製到 `docs/evidence/`。
- 展會：新子資料夾 Exhibition；已摘要的 EV 報告 #32、#35、#36、#41 從 Market Trend 改到 Exhibition；「待確認 Q3」註記清除（#878 主要主題是 TE-25，維持 Technology）。
- 展會盤點：`python -m mir review --ev` 產生 `output/ev_inventory.md`。EV 共 205 篇：高 1、中 20、低 135、無關 34、未篩選 15（社群網站排除 9、超過 24 個月 6）。「低」主要是展會官網或活動頁（日期、議程、報名、導覽，沒有分析或會後重點）、廠商參展宣傳，以及和工業網路／工業電腦關聯弱的展後回顧；AI 判的類型是新聞稿 121、產品頁 14。只盤點，篩選規則沒改。
- 競爭者：14 家加到 `config/summarize.toml` 的 `[[extra_competitors]]`（CX-01 到 CX-14），用來把報告分到 Competitors；還沒有對應的搜尋主題。品質檢查重跑：0 篇分類改變。主旨（標題、摘要第一句）有新競爭者的 3 篇（#243、#675、#712）同一句也有 Excel 的 6 家之一，本來就在 Competitors；另有 19 篇只在重點或讀者理由的業者名單提到，依規則不改。
- 資料庫快照：這次品質檢查前的備份改名移到 `data/backups/mir-stage1-accepted-20261125.db`，當作階段 1 驗收版快照（人工抽查用的就是這份資料；EV 報告在快照裡還是 Market Trend）。`data/backups/` 在 .gitignore，不進 Git，不要刪。

## 階段 1 完成標準對照（路線圖第 9 節）

| 標準 | 狀態 | 證據 |
|---|---|---|
| 執行一次產出 10 篇以上有摘要的報告 | 完成 | 35 個 P1 主題一次執行（run_id `e7dc6b90451a49ccb877e2d4590624a3`）產出 58 篇摘要；之前 `--topics MT-08,CP-02` 產出 24 篇 |
| 每篇都有原文連結 | 完成 | 138 篇已摘要的報告都有 url |
| 人工抽查 10 篇，摘要中的數字都能在原文找到 | 完成（2026-11-25） | 使用者人工抽查 seed 20261115 的 10 篇，35 組數字全部正確：`docs/evidence/stage1_spotcheck_20261125.md`。程式抽查 `python -m mir review --sample 10 --seed 2115`：74 個引用數字全部對回原文 |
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

## 已完成的模組（全部 515 個測試通過；後端 API 見上方 s16）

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

1. **2026-12-04 起剩下的階段 2 與投稿**（等使用者選）：s20 上傳頁、s24 PWA、s27 階段 2 驗收、s28 點數字跳出處、s29 花費儀表；投稿 s30 Skill.md、s31 簡報、s32 Demo 影片腳本、s33 client 第一次投稿（截止 2026/12/31）。
   - 舊紀錄：s18/s19 的驗收或補強（s17 已通過手動驗收）；s21、s22 已完成。
   - s24：PWA。s26 部署到 Agent37：由 FastAPI 用明確路由提供 `web/dist/`（前端計畫第 6.3 節）、`COOKIE_SECURE=true`、視需要設 `TRUSTED_PROXIES`、SSRF 的 DNS rebinding 一起處理；請 client 在 Mac Safari 實際走一次。
2. **n2 全部主題實跑**（之後做）：全部主題再跑一次，待摘要的「中」112 篇一起補摘要（估 US$3.6）；#106、#109、#529 一起重新摘要（見已知問題）；#795 仍需人工確認。
   - n2 待辦：全部主題實跑時，一起新增 14 家的搜尋主題；跑前先估 Tavily 次數和花費給使用者確認。
   - n2 待辦：展會搜尋詞與篩選規則等 client 回答「想看哪種展會內容」再改。依據是 EV 盤點（2026-11-25，`output/ev_inventory.md`）：EV 共 205 篇，高只有 1 篇（#878，主要主題是 TE-25）、中 20、低 135、無關 34、未篩選 15。「低」主要原因：展會官網或活動頁只有日期、議程、報名、導覽，沒有分析或會後重點；廠商參展宣傳或贊助稿；和工業網路／工業電腦關聯弱的展後回顧（PLM、雲端、AI 軟體或同名但無關的論壇）。
3. 階段 2 其他項目：儀表板、四份電子報、上傳、匯出（子資料夾含 Exhibition）、PWA、部署、排程。

## 可考慮的改進（未做）

- 業務從來不是主要讀者，PM 從來沒有 1 分：目前報告多是市場與法規，缺少客戶專案與標案類來源；階段 2 擴大搜尋主題後再看分布。
- 數字檢查只比對阿拉伯數字，中文寫的數字（例如「七項」）不會被檢查（已知限制，未修）。
- 關鍵數據的「市場規模」與「金額」靠原句是否有 market、size 等字判斷，#83 的市場數字被標成金額。
- summarize 的 system prompt 約 2,100 tokens（v2 更長），主要花費在 thinking 與輸出。可試 effort low。
- 擷取逾時 20 秒有 5 篇失敗，可考慮調高，或在排程中重試。

## 階段 2 再做（已決定）

- `--retry-failed` 放進排程：只重試逾時、5xx、連線錯誤；同一篇最多 3 次，超過標「永久失敗」。
- 儀表板上「只有摘要」、「需人工確認」、「近似重複」、「內容不足」要明顯標示。

## client 回覆（2026-11-22）

- Q1：找資料每月 6–8 小時；整理 4–6 小時；寄送「3.2–3 小時」**待確認**（可能是 2–3 小時）。效益分數的省下時間只算找資料加整理（每月約 10–14 小時），不算寄送（系統不寄信）。
- Q2：同意目前的資料來源（已知付費網站常只有搜尋摘要）。
- Q3：展會類獨立一個類別和資料夾（已做：Exhibition）。
- Q4：14 家建議競爭者要納入（已做：分類用；搜尋主題未加）。

## 待 client 確認

- Q1 寄送時數「3.2–3 小時」是什麼意思（2026-11-25 仍在等 client 回覆，維持待確認）。
- 想看哪種展會內容（決定 n2 的展會搜尋詞與篩選規則）。
- 付費網站、轉售網站、轉載網站清單（`config/extract.toml`、`config/quality.toml`）由 client 自行增減。

## 已知問題（階段 2 補摘要時一起處理，現在不重新摘要）

- #106：32% 原文是「同一份調查中」的製造商，摘要寫「僅 32% 製造商」容易讀成全部製造商；罰款那句少了「取較高者」。
- #109：研發理由把 24 小時寫成「判斷是否受影響」的期限，原文是「提出預警」的期限。
- #529：說 802.1AS、802.1Qbv「是主要採用標準」，原文只說越來越多人採用，語氣太強。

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
