# 目前進度

最後更新：2026-11-11

## 現在在哪個階段

階段 1（第一步）：專案骨架完成，尚未寫功能程式。

## 2026-11-11 骨架

- `git init` 完成，第一次 commit 已推到 GitHub 私人儲存庫 `acgedd/market-intel-digest`（main）。
- 內部文件（`docs/requirements/`、`docs/competition/`、`data/*.xlsx`）不進 Git，只在本機。測試要用假資料，不依賴這些檔案。
- `.gitignore`：排除 `.env`、資料庫、`__pycache__`、`.venv`、`node_modules`、`Confidential/`。
- `requirements.txt`、`.env.example`、`pyproject.toml`（pytest 設定 `src` 路徑）。
- `src/mir/`、`src/mir/prompts/`、`tests/`。
- `.venv` 用 Python 3.14 建立，所有套件安裝成功、import 正常。

## 已完成

- 讀完需求規格書、RFD、關鍵字清單、收件人名單、比賽規則與評分尺規、投稿範本、高分示範作品。
- 路線圖 v2：`docs/planning/ROADMAP_市場情資自動化系統_v2.md`
- CLAUDE.md 與 `docs/memory/`
- 使用者已申請 Claude API。
- 使用者電腦已有：Python 3.14、Git、Node.js。沒有 Docker（階段 2 才需要）。

## 下一步（階段 1）

依 `docs/planning/PROMPTS_ClaudeCode.html` 的順序進行。

1. （已完成）git init 與專案骨架。
2. （已完成）使用者建立 `.env` 並填入 key。
3. （已完成 2026-11-11）`keywords.py`：讀三個工作表，只取啟用 = Y。19 個測試通過。實際檔案：59 個主題（P1 40、P2 15、P3 4），產品線 9，排除與消歧 20。執行：`$env:PYTHONPATH="src"; .\.venv\Scripts\python.exe -m mir.keywords`。尚未寫入動態紀錄（等 `db.py`）。
4. （已完成 2026-11-11）`db.py`：reports、activity_log 兩張表；`log_activity()`、`recent_activity()`、`init_db()`、`new_run_id()`。錯誤訊息中像 API key 的字串會遮蔽；寫入失敗會印到 stderr 並拋出。21 個測試，全部 40 個測試通過。`mir.db` 已建立（含一筆 smoke_test 紀錄）。尚未 commit。
5. （已完成 2026-11-11）`llm.py`：`call_haiku()`（effort 預設 low）、`call_sonnet()`（開啟 server-side fallback）；每次呼叫寫 activity_log（tokens、估計費用、stop_reason、拒絕/截斷）。prompt 用 `mir.prompts.load_prompt()` 讀 `src/mir/prompts/*.md`。實際 Haiku 測試呼叫成功（20/4 tokens，US$0.000004），key 可用。全部 52 個測試通過。尚未 commit。
6. 搜尋、擷取、去重、篩選、摘要，最後跑一次看能不能產出 10 篇。

## 使用者要自己做的

- 申請 Tavily 免費 API key。
- 在 GitHub 開私人儲存庫。
- 把 key 自己貼進 `.env`（不要貼在對話裡）。

## 待 client 確認

- 整理人實際每月花幾小時（效益分數依據）。
- 路線圖第 6 節的資料來源是否同意。
- 展會類報告歸到哪個子資料夾。
- 「建議補充競爭者」14 家是否納入。

## 已知風險

- 規則第 12 條：機密資訊與未授權第三方內容不得輸入未經公司核准的外部 AI。使用者表示 Claude 可用；內部購買報告上傳前仍要小心。
- 投稿資格：作品須由投稿者本人或團隊完成，由 client 自行處理。
