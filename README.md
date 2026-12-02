# 市場情資自動化系統（MIR 報告蒐集與分享）

讓 AI 定時蒐集產業報告、寫摘要；client 在儀表板挑選與歸類後，系統產生四類讀者的電子報內容（寄信由 client 自己處理）。

## 資料夾結構

```text
AI automation workflow project/
├── CLAUDE.md              給 Claude Code 讀的專案規則
├── README.md              這份說明
├── docs/
│   ├── competition/       AI 創客獎的規則、評分尺規、投稿範本、高分示範作品
│   ├── requirements/      客戶給的需求文件（不要改內容）
│   │   ├── 市場情資自動化系統需求規格書_繁體中文_v2.md
│   │   └── RFD_市場情資自動化系統_草稿.md
│   ├── memory/            決策紀錄與目前進度
│   └── planning/          我們自己的規劃文件
│       ├── ROADMAP_市場情資自動化系統_v2.md   目前版本
│       ├── ROADMAP_市場情資自動化系統_v1.md   舊版紀錄
│       ├── PROMPTS_ClaudeCode.html   給 Claude Code 的指令順序（用瀏覽器開）
│       └── PROMPT_路線圖提示詞_優化版.md
└── data/                  系統會讀取的資料
    ├── MIR_報告關鍵字清單_v1.xlsx
    └── 收件人名單_範例.xlsx
```

## 先看哪一份

1. `docs/planning/ROADMAP_市場情資自動化系統_v2.md`：要做什麼、分幾個階段、用哪些技術。
2. `docs/requirements/市場情資自動化系統需求規格書_繁體中文_v2.md`：系統的詳細需求。
3. `data/MIR_報告關鍵字清單_v1.xlsx`：AI 搜尋與判斷相關度的依據。

## 安裝

```powershell
py -3.14 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt   # 所有套件都鎖定版本
.\.venv\Scripts\python.exe -m pytest -q                          # 全部測試
```

## 後端 API（階段 2，s16）

會改資料的 API 只有登入、登出，以及 s21「挑選與歸類」的採用／不採用、改分類（另有匯出 zip）。計畫與決定：`docs/planning/stage2_backend_plan.md`、`docs/planning/s21_backend_plan.md`。

1. 產生帳號密碼（密碼不會顯示在畫面上），把印出的三行貼進 `.env`：

   ```powershell
   $env:PYTHONPATH="src"
   .\.venv\Scripts\python.exe -m mir.api hash-password
   ```

2. `.env` 再加上 `COOKIE_SECURE=false`（本機 http 開發用；部署到 Agent37 一定要改成 `true`）。其他欄位見 `.env.example`。
3. 開發時用資料庫複本，不要直接讀寫正式 `mir.db`：

   ```powershell
   Copy-Item data\backups\mir-stage1-accepted-20261125.db $env:TEMP\mir-dev.db
   $env:MIR_DB_PATH="$env:TEMP\mir-dev.db"
   .\.venv\Scripts\python.exe -m mir.api migrate  # 加 s21 的兩個表（先自動備份；已是最新就不動）
   .\.venv\Scripts\python.exe -m mir api          # http://127.0.0.1:8000
   ```

   2026-11-28 之前建立的資料庫沒跑過 `migrate` 時，API 會拒絕啟動並提示這個指令。

4. 瀏覽器開 `http://127.0.0.1:8000/api/health` 看到 `{"ok":true}`。`/docs`（API 說明頁）要先登入。
5. 測試即時動態：另一個視窗設好同樣的 `MIR_DB_PATH` 後執行 `python -m mir.api fake-activity`，每秒寫一筆假紀錄到複本（指向正式 `mir.db` 會拒絕）。

登入資料存在 `data/auth.db`（不進 Git）。API 不回傳報告全文，也不提供專案裡的任何檔案。

寫入 API（s21）：`PUT /api/reports/{id}/decision`、`PUT /api/reports/{id}/classification`，要登入，並帶標頭 `X-MIR-Request: 1`、`Content-Type: application/json`，來源網址要和伺服器相同（代理改寫 Host 時用 `.env` 的 `MIR_ALLOWED_ORIGINS`；登入、登出也做同樣的來源檢查）。人工分類存在獨立的表，自動分類不會被覆蓋，可改回自動值。`GET /api/curation/export` 下載 zip：只含已採用的報告，依「文件庫／子資料夾」分資料夾，每篇一個 `.md`（摘要、重點、關鍵數據與引用句、原文連結），附 `metadata.csv`；不含全文。

## 部署（s26 準備）

正式環境由同一個 FastAPI 提供前端（`.env` 的 `MIR_WEB_DIST`），不用 StaticFiles。部署包與伺服器指令：

```powershell
.\scripts\make_deploy_bundle.ps1 -DbPath <資料庫> -KeywordsPath <關鍵字 Excel>   # 第一次上線（含資料庫複本）
.\scripts\make_deploy_bundle.ps1 -CodeOnly -KeywordsPath <關鍵字 Excel>          # 之後更新（只有程式）
.\.venv\Scripts\python.exe scripts\verify_deploy_bundle.py --browser             # 用假資料驗證部署包
```

部署包不含 `tests/`、`docs/`、`CLAUDE.md`、`.env`、`auth.db`；關鍵字 Excel 不上伺服器，只帶主題 ID 與中文名稱（`data/topic_names.json`，`.env` 的 `MIR_TOPIC_NAMES`）。伺服器上每一行指令見 `docs/planning/deploy_agent37.md`。

## 前端儀表板（階段 2，s17）

React、TypeScript、Vite、Tailwind CSS，放在 `web/`。目前有登入、即時動態、挑選與歸類（含報告清單、採用與分類、匯出）、報告詳細、電子報；上傳、設定在選單上顯示「尚未開放」。計畫與決定：`docs/planning/stage2_frontend_plan.md`。需要 Node.js 24 以上。

```powershell
cd web
npm ci                 # 照 package-lock.json 安裝（版本全部鎖定）
npm run dev            # http://127.0.0.1:5173，/api 會轉給 127.0.0.1:8000 的後端
npm test               # 單元測試（Vitest，不連網）
npm run build          # 型別檢查並建置到 web/dist/
npx playwright install chromium webkit   # 第一次跑端到端測試前
npm run e2e            # 端到端測試（Chromium、WebKit），用暫存測試資料庫與隨機帳密，不碰正式 mir.db
```

開發時先照上一節啟動後端（8000 埠），再 `npm run dev`，瀏覽器開 `http://127.0.0.1:5173` 登入。前後端看起來是同一個網址，所以不用 CORS。正式部署時由 FastAPI 直接提供 `web/dist/`（見下一節）。

## 約定

- 文件用繁體中文，程式碼、套件名、資料夾名用英文。
- 後端程式碼在 `src/mir/`，測試在 `tests/`；前端在 `web/`（測試在 `web/src/**/*.test.ts(x)` 與 `web/e2e/`）。
- API key 與密碼只放在 `.env`，不放進 Git。
