# CLAUDE.md

這個檔案給 Claude Code 每次開啟專案時自動讀取。

## 專案一句話

市場情資自動化系統：AI 定時蒐集工業網路與工業電腦的產業報告、寫摘要，client 在儀表板挑選後，系統產生四類讀者的電子報建議。用來參加 Moxa AI 創客獎（投稿截止 2026/12/31）。

## 怎麼跟使用者溝通

- 使用者是台灣的初學者學生，幫 client 做這個專案。
- 用簡短、白話的繁體中文。專有名詞第一次出現時用一句話解釋。
- 程式碼、變數、檔名、commit 訊息用英文。
- 使用者常用語音輸入，可能出現簡體字或同音錯字，直接理解原意，不用提醒。
- 精簡，不寫客套話，不重複總結。
- 大型任務（大量程式、重寫文件、批次操作）先用兩三句說明做法，等使用者確認再動手。
- 正式文件與報告不用表情符號。

## 必讀文件

- 目前計畫：@docs/planning/ROADMAP_市場情資自動化系統_v2.md
- 決策紀錄：@docs/memory/DECISIONS.md
- 目前進度：@docs/memory/STATUS.md
- 詳細需求：`docs/requirements/市場情資自動化系統需求規格書_繁體中文_v2.md`
- 比賽規則與評分：`docs/competition/`（PDF 與 PPTX）

## 硬性規則（任何時候都不能違反）

1. 不讀取、不分析 Confidential 資料夾的檔案。
2. 摘要與電子報不得出現原文沒有的數據；每篇報告都附原文連結。
3. 付費或限制轉載的內容只留連結與摘要，不下載原檔。
4. 系統不寄信、不寫入任何信箱。只產生內容，client 自己寄。
5. 不使用中國的 AI 模型。
6. API key 只放在 `.env`，絕不 commit、絕不印到畫面或紀錄裡。
7. 不修改 `docs/requirements/` 和 `docs/competition/` 裡的檔案（那是客戶與主辦單位的原始文件）。
8. 任何步驟失敗都要記錄並顯示，不能靜默略過。

## 技術選擇

- Python 3.12+（使用者電腦是 Python 3.14、Windows、PowerShell）
- AI：Anthropic Python SDK。`claude-haiku-5-5` 篩選相關度；`claude-sonnet-5-5` 摘要、分類、寫電子報
- 搜尋：Tavily API，加上 RSS（feedparser）
- 擷取：httpx、trafilatura、pypdf；上傳檔案用 python-pptx、python-docx
- 資料：SQLite、SQLAlchemy；AI 輸出用 Pydantic 驗證
- 後端：FastAPI，即時動態用 Server-Sent Events
- 前端：React、TypeScript、Vite、Tailwind CSS，做成 PWA
- 測試：pytest
- 部署：開發先在 Windows 本機（localhost），完成後搬到 Agent37 沙盒；client 在 Mac 用瀏覽器開啟

## 資料夾結構

```text
CLAUDE.md                 本檔
README.md                 給人看的專案說明
docs/
  requirements/           客戶需求（唯讀）
  competition/            比賽規則、評分尺規、投稿範本（唯讀）
  planning/               路線圖、提示詞
  memory/                 決策紀錄、目前進度（Claude 要維護）
data/                     關鍵字清單、收件人名單（系統讀取）
src/mir/                  程式碼（階段 1 建立）
tests/                    自動測試
.env                      API key（不進 Git）
.env.example              key 的範本
```

## 程式慣例

- 呼叫 AI 的程式集中在 `src/mir/llm.py`，其他地方不直接呼叫 SDK，方便之後換模型。
- 每個流程步驟都寫一筆動態紀錄（時間、步驟、關鍵字 ID、來源、結果數量、原因、tokens、錯誤），給儀表板即時顯示。
- prompt 放在獨立檔案（例如 `src/mir/prompts/`），不要寫死在程式中間。Skill.md 會公開主要 prompt。
- 新功能要有對應的 pytest，特別是去重、Confidential 封鎖、分類對應。

## 每次工作結束前

1. 更新 `docs/memory/STATUS.md`：做完什麼、下一步、卡在哪裡。
2. 有新決定就在 `docs/memory/DECISIONS.md` 加一行（日期、決定、原因）。
3. 使用者要求時才 commit 和 push。GitHub 儲存庫必須是 private。
