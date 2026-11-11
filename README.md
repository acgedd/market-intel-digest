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

## 約定

- 文件用繁體中文，程式碼、套件名、資料夾名用英文。
- 之後的程式碼放在 `src/`（開始寫程式時再建立）。
- API key 與密碼只放在 `.env`，不放進 Git。
