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

只讀取；除了登入、登出，沒有會改資料的 API。計畫與決定：`docs/planning/stage2_backend_plan.md`。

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
   .\.venv\Scripts\python.exe -m mir api          # http://127.0.0.1:8000
   ```

4. 瀏覽器開 `http://127.0.0.1:8000/api/health` 看到 `{"ok":true}`。`/docs`（API 說明頁）要先登入。
5. 測試即時動態：另一個視窗設好同樣的 `MIR_DB_PATH` 後執行 `python -m mir.api fake-activity`，每秒寫一筆假紀錄到複本（指向正式 `mir.db` 會拒絕）。

登入資料存在 `data/auth.db`（不進 Git）。API 不提供任何檔案下載，也不回傳報告全文。

## 前端儀表板（階段 2，s17）

React、TypeScript、Vite、Tailwind CSS，放在 `web/`。目前有登入、即時動態、最近的報告、報告詳細；上傳、挑選與歸類、電子報、設定在選單上顯示「尚未開放」。計畫與決定：`docs/planning/stage2_frontend_plan.md`。需要 Node.js 24 以上。

```powershell
cd web
npm ci                 # 照 package-lock.json 安裝（版本全部鎖定）
npm run dev            # http://127.0.0.1:5173，/api 會轉給 127.0.0.1:8000 的後端
npm test               # 單元測試（Vitest，不連網）
npm run build          # 型別檢查並建置到 web/dist/
npx playwright install chromium webkit   # 第一次跑端到端測試前
npm run e2e            # 端到端測試（Chromium、WebKit），用暫存測試資料庫與隨機帳密，不碰正式 mir.db
```

開發時先照上一節啟動後端（8000 埠），再 `npm run dev`，瀏覽器開 `http://127.0.0.1:5173` 登入。前後端看起來是同一個網址，所以不用 CORS。正式部署（s26）時由 FastAPI 直接提供 `web/dist/`。

## 約定

- 文件用繁體中文，程式碼、套件名、資料夾名用英文。
- 後端程式碼在 `src/mir/`，測試在 `tests/`；前端在 `web/`（測試在 `web/src/**/*.test.ts(x)` 與 `web/e2e/`）。
- API key 與密碼只放在 `.env`，不放進 Git。
