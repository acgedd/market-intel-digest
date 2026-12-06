# 開發進度表

最後更新時間：2026-12-01 晚上
目前在做什麼：s21 五個 low 修完並部署到 Agent37（`c86e3a7`），伺服器 AI key 已放好，使用者實測挑選與英文版都正常。本機 worktree 與已併入的分支已清。下一步：s22 電子報（先寫計畫給使用者確認）；伺服器舊版要不要刪等使用者決定。

步驟內容依 `docs/planning/PROMPTS_ClaudeCode.html`；產品範圍依 `ROADMAP_市場情資自動化系統_v2.md`。

狀態只有四種：未開始、進行中、待審查、完成。只有 reviewer 確認通過而且已 commit，才標「完成」並填 commit hash（s15、n1、s16、s17、s18、s19 是在建立本表之前完成的）。

## 階段 1 與階段 2

| 步驟 | 名稱 | 狀態 | 負責人 | commit | 說明 |
|---|---|---|---|---|---|
| s15 | 階段 1 驗收 | 完成 | 使用者、Claude | `1ca68e3` | 人工抽查 10 篇、35 組數字全部正確 |
| n1 | 跟 client 確認 Q1 到 Q4 | 完成 | 使用者 | `1ca68e3` | client 2026-11-22 回覆；Q1 寄送時數仍待確認 |
| s16 | 後端 API | 完成 | Claude | `cfa8a71` | A1 到 A5，登入、報告、動態紀錄、SSE |
| s17 | 前端骨架 | 完成 | Claude | `72add4e` | F1 到 F6；使用者手動驗收紀錄在 `66abd06` |
| s18 | 即時動態頁 | 完成 | Claude | `68b39ff` | 已由 s17 完成 |
| s19 | 最近的報告頁 | 完成 | Claude | `1eb69ae` | 已由 s17 完成（清單 `78f4663`、詳細 `1eb69ae`） |
| s20 | 上傳頁 | 已部署（2026-12-05，伺服器跑 `5050a3d`，70 MB 上傳測試通過；真實 AI 實測通過，證據 `docs/evidence/s20_realtest_20261205.md`）：測試鎖 `823ecf8`；前端 `bc9fefe`；後端 5 輪審查修正；e2e 修正 `d86c00d`、`5bb1dc7`；全部測試通過，對照表在 s20 計畫「完成紀錄」 | 經理；QA-back、QA-front、RD-back、RD-front（Sonnet） | `5bb1dc7` | PDF、PowerPoint、Word、Excel 上傳，Confidential 一律拒絕；計畫 `s20_upload_plan.md`、例子 `docs/features/s20_upload.feature` |
| s21 | 挑選、歸類、匯出 | 完成 | s21-backend（後端）；s21-front-a、s21-front-b（前端，Sonnet） | `06d6862` | 後端 `a8c2710`；前端 C1 `6108017`、C2/C4 `b23fd49`、C5 `670cc3e`+`9f556e7`、C3/C6 `d695d33`+`c4cedd8`、收尾 `a23b9ac`+`06d6862`。每個檢查點 reviewer 審過（中間兩次 BLOCK 已修）；e2e 在 Chromium、WebKit 下載 zip 檢查資料夾結構通過。剩下的 low 見「上線前加固」（2026-12-01 修完）。2026-12-01 已部署到 Agent37（`c86e3a7`） |
| s22 | 電子報 | 完成 | 經理 Claude；worker s22-b1、s22-f1（Sonnet） | | 計畫 `docs/planning/s22_newsletter_plan.md`（使用者 2026-12-01 核准）。F1 完成（`8831d67`、`1d60e7f`，reviewer PASS，修 3 個 low；Vitest 340）。F2 完成（`c53f118`、`1c95c52`，reviewer 第一輪 FAIL 一個 medium（產生四份時其他分頁的修改會被蓋掉）、修後 PASS；Vitest 363）。B1 完成（`8ac775c`、`83c0998`，merge `032d81d`；reviewer 第一輪 FAIL 一個 medium（標題、AI 文字可插入 Markdown 連結，安全檢查也提出），修後 PASS；pytest 1511+1 skip）。B2 完成（`d5f084e`、`8f22f1b`，reviewer PASS，修 5 個 low：`</reports>` 防護、AI 漏寫不放舊摘要、未預期錯誤要記錄、產生期間別處修改不覆蓋、日期用台灣時間；pytest 1563+1 skip）。B3 完成（`c7215a2`、`21cae32`、`692189b`，reviewer PASS，修 2 個 low：太長改中文訊息；重寫時間上限 150 秒、重寫不重試，最壞 270 秒 < 前端 300 秒；pytest 1610+1 skip）。E1 完成（`4646e07`，reviewer PASS）。main `4646e07` 全部測試：pytest 1612、Vitest 363、build、e2e 27+1 skip。程式全部完成。2026-12-02 本機實測三次（US$0.86，證據 `docs/evidence/s22_newsletter_live/`）；字數改成目標與上限分開（`71f45a0`，worker s22-length（Sonnet），reviewer PASS，pytest 1617+1 skip）。2026-12-02 部署到 Agent37（`1ee844d`，第 11 節，migrate 建 `newsletter_drafts`，公開網址檢查全過）。2026-12-02 使用者在 Safari 試用通過（產生、修改儲存、複製到郵件、下載） |
| s22 後續 | 「最近的報告」併入「挑選與歸類」 | 已部署 | 經理 Claude；worker merge-reports（Sonnet） | `9f50526` | 使用者 2026-12-02 決定合併。reviewer 沒有 high／medium。pytest 1617+1 skip、Vitest 359、build、e2e 31+1 skip。2026-12-02 部署到 Agent37（`1099be0`，PID 681，公開網址檢查全過）；使用者 Safari 確認成功 |
| s23 | 設定與排程 | 完成（使用者已確認；2026-12-04 已部署、實測成功） | 經理 Claude；worker（Sonnet） | `26f0d4e`（A1 merge）；E1 見本次 commit | 計畫 `docs/planning/s23_schedule_plan.md`（2026-12-03）。K1 關鍵字 JSON（merge `56eb3ca`）、S1 設定表與每月上限（merge `4f2cd7f`）、R1 重試規則、固定 DNS、PDF 記憶體上限（merge `ddb828f`）、P1 排程器與 scheduled-run（merge `6580689`）、F1 設定頁與花費紅字（merge `5f3f250`）、A1 設定 API 與立即執行（merge `26f0d4e`）、E1 e2e 與文件（本次 commit，另修 A1 審查剩下的 2 個 low：損壞文字、`settings_damaged` 不再每次 GET 都記）。程式全部做完，全部用假 client、假 Tavily、假 spawn，沒有花錢、沒有連 Agent37、沒有 push。待使用者：確認 C1–C14 與經理選擇（`docs/memory/DECISIONS.md` 2026-12-04）；之後先問才做：本機用 1 個主題實測一次、部署到 Agent37（`deploy_agent37.md` 第 15 節）、放 Tavily key、設定 cron-job.org |
| n2 | 全部主題實跑 | 未開始 | 未指定 | | 會花錢，跑前先估費用給使用者確認 |
| s24 | PWA | 未開始 | 未指定 | | manifest、圖示、service worker |
| s25 | 開 Agent37 沙盒 | 完成 | 使用者 | | 執行個體 `8i5z93vsk3`（mir-newsletter） |
| n3 | 部署前資安修正 | 完成 | deploy、s21-backend | `055ad4c` | 對外網址讀不到 .env、資料庫、上傳檔、output（`81d3788`）；斜線 404（`cf51ff1`）；登入 Origin 檢查、編號上限、數字截短、每篇原文上限（`055ad4c`）；都經審查。DNS rebinding 延到 s20，見下方資安待辦 |
| s26 | 部署到 Agent37 | 完成 | 使用者（上線、驗收）；deploy（準備完成） | `d80927a` | 伺服器跑 `acd3478`（程式和 main 相同）。使用者驗收通過：第 9 節 X-Real-IP 偽造測試（2026-11-29，之後設 `TRUSTED_PROXIES=10.90.0.1`）、第 10 節 Mac Safari 16 項（使用者自己做，`deploy_check` 有出現）、10.3 睡眠（閒置 15 分鐘睡，叫醒 1 秒）與重開機（7 秒回應）（2026-11-30）。帳密已在驗收後當面告訴 client。第 11 節更新流程留到下次改程式時實測 |
| e1 | 摘要中英文切換（使用者 2026-11-30 新增） | 完成（等部署） | Claude | （見本次 commit） | 報告頁「中文／English」；按 English 時伺服器用 Sonnet 從原文寫英文摘要、重點、讀者理由並保存；同一套數字檢查；每 24 小時上限 US$1；伺服器 key 用 `scripts/set_server_ai_key.py` 放（部署文件第 14 節）；reviewer 審查沒有阻擋，High 1、Medium 2–5、Low 7–10 已修 |
| ui | UI 深色改版 | 完成並部署（2026-12-06）：使用者目視驗收通過，加「已採用 N」（UC-14）；main `ac0d420` 已 push；Agent37 跑 `ac0d420`（pytest 2372+2 skip、Vitest 624、build、e2e 89+1 skip、部署包驗證 615 項） | 經理 Claude；worker A（任務 1–3a）、worker B（3b、5）、QA/RD（4a、4b）（Sonnet） | `98c9476`（文件） | 設計 `docs/superpowers/specs/2026-12-05-ui-dark-redesign-design.md`；計畫 `docs/superpowers/plans/2026-12-05-ui-dark-redesign.md`；例子 `docs/features/ui_curate.feature`；分支 `feat/ui-dark`（經理 worktree `.claude/worktrees/mgr-ui`） |
| i18n | 介面中英切換 | 完成並部署（2026-12-06）：使用者目視驗收通過；Agent37 跑 `65776f3`（migrate 加 activity_log 兩欄）；L-14 英文字體等使用者選：pytest 2496+2 skip、Vitest 782+1 skip、build、e2e 147+1 skip、部署包驗證 624 項 | 經理 Claude；QA、RD A／B／C1／C2、e2e 修正（Sonnet） | `65776f3` | 計畫 `docs/planning/i18n_plan.md`；例子 `docs/features/i18n.feature`（L-01–L-15）；分支 `feat/i18n`（經理 worktree `.claude/worktrees/mgr-i18n`） |
| motion | 動態設計（成功回饋與通知） | 完成並部署（2026-12-07）：Agent37 跑 `f04d6ef`；Vitest 830+1 skip、build、e2e 155、pytest 2496+2 skip、部署包驗證 624 項；等使用者目視 | Claude（自己寫）；reviewer（Sonnet） | `f04d6ef` | 設計 `docs/superpowers/specs/2026-12-06-motion-design.md`；例子 `docs/features/motion.feature`（M-01–M-16）；分支 `feat/motion` |
| s27 | 階段 2 驗收 | 未開始 | 未指定 | | 依路線圖完成標準逐條檢查 |

## 階段 3

| 步驟 | 名稱 | 狀態 | 負責人 | commit | 說明 |
|---|---|---|---|---|---|
| s28 | 證據對照 | 未開始 | 未指定 | | 後端 `number_evidence` 與詳細頁對照表已在 s16、s17 做好；點數字跳到出處尚未做 |
| s29 | 花費儀表 | 未開始 | 未指定 | | 本月花費、各模型用量 |
| n4 | 準備評估集 | 未開始 | 未指定 | | 挑 20 篇匯出給使用者標註 |
| n5 | 標註評估集 | 未開始 | 使用者 | | 使用者自己填 |
| n6 | Prompt 回歸測試 | 未開始 | 未指定 | | `python -m mir eval` |
| s30 | 產生 Skill.md | 未開始 | 未指定 | | 依投稿範本五個項目 |
| s31 | 投稿簡報內容 | 未開始 | 未指定 | | 效益數字待 client 提供 |
| s32 | Demo 影片腳本 | 未開始 | 未指定 | | 3 到 5 分鐘，用測試資料 |
| s33 | client 第一次投稿 | 未開始 | client | | 取得 AI 評審評語 |
| s34 | 依評語改進 | 未開始 | 未指定 | | 可重複到截止日 2026/12/31 |

## 最後階段：資安加固（s31、s32 之後，V3 定稿之前）

| 步驟 | 名稱 | 狀態 | 負責人 | commit | 說明 |
|---|---|---|---|---|---|
| 資安加固 | 投稿前資安檢查 | 待辦 | 未指定 | | pip-audit、npm audit、bandit、semgrep、gitleaks、OWASP ZAP 基本掃描；只讀 reviewer 依 OWASP Top 10 審查；安全標頭與限流；輸出「做了／沒做」清單。DNS rebinding 不在此項，維持跟 s20 綁定，並在伺服器排程之前完成 |

## 待決定（要在 n2 實跑之前決定）

| 事項 | 目前決定 | 何時決定 |
|---|---|---|
| 新資料怎麼進伺服器 | 第一次上線整包上傳資料庫；之後更新只換程式，保留伺服器資料庫，`report_curation`、`curation_history` 不得被覆蓋。新報告是由伺服器直接跑流程，還是用「只新增、不覆蓋人工值」的匯入指令，尚未決定 | s23 已決定（使用者 2026-12-03）：伺服器自己蒐集，關鍵字轉 JSON 打包，見 `docs/planning/deploy_agent37.md` 第 15 節 |
| 抓取全文時，對像 key 的字串做遮蔽 | 待辦。首次上線部署包只在備份副本上把 18 篇 tavily.com 網頁的公開佔位字串（`tvly-` 接 `YOUR_API_KEY`）改成「（API key 範例已移除）」，正式 mir.db、掃描規則、程式都沒改。n2 可能再遇到同類網頁，也可能遇到真的外洩的 key，部署包掃描會擋下 | n2 實跑之前決定要不要做 |

## 投稿價值與證據

| 步驟 | 名稱 | 狀態 | 負責人 | commit | 說明 |
|---|---|---|---|---|---|
| V1 | 價值試算表 | 未開始 | 使用者 | | 年度節省時間與成本，附假設與出處；等 client 回覆 |
| V2 | 12 月實測 | 未開始 | 使用者 | | client 用系統做一次電子報並記錄時間 |
| V3 | 投稿文件八項對照 | 未開始 | 使用者與 Claude 聊天 | | 用評分標準八項當標題，每項附證據與數字 |

## 資安待辦

| 項目 | 處理 | 何時 |
|---|---|---|
| `.env`、資料庫、上傳檔、`output/` 不能從對外網址讀到 | 完成：正式模式只用明確路由提供 `web/dist/`，禁止路徑登入前後都 404，頁面加斜線也 404，有測試（`81d3788`） | n3 |
| SSRF 的 DNS rebinding（`src/mir/extract.py`） | 完成（s23 R1，merge `ddb828f`）：連線時固定用剛檢查過的 IP，保留 Host 與 TLS SNI。原問題：`PoliteFetcher.check_address` 先用 `getaddrinfo` 確認 IP 是公開位址，但之後 httpx 連線時又查一次 DNS；惡意 DNS 可以第一次回公開 IP、第二次回內網 IP。修法：連線時固定用剛檢查過的 IP（保留 Host 與 TLS SNI），或在自訂 transport 檢查實際連到的 IP；每次轉址和 robots.txt 都要套用 | 和 s20 一起做；必須在伺服器開始排程跑 pipeline（s23、s26）之前完成 |
| `/api/` 網址結尾多斜線會 307 轉址，TLS 代理後面變成 `http://` | 完成：一律回 404、不轉址（`cf51ff1`，審查通過，真的 uvicorn 驗證） | 完成 |
| 網頁模式關閉（只有本機開發）時 `/docs/`、`/openapi.json/` 仍 307 | 正式模式已是 404；本機開發不經 TLS 代理，暫不處理 | 視需要 |
| 舊的報告詳細路由 `GET /api/reports/<超大編號>` 回 500（SQLite 整數放不下） | 完成：超大編號回 422、範圍內找不到回 404（`d763aa3`，審查通過，merge `055ad4c`） | 完成 |
| 登入、登出沒有來源檢查（WebKit 實測：別的網站可鎖住 client 的 IP 15 分鐘、可強制登出） | 完成：Origin 檢查，不符回 403、不計入鎖定（`4802d51`，審查通過，merge `055ad4c`） | 完成 |
| 數字原句截短可能切在別的數字中間（「1,500億美元」→「…500億美元」） | 完成：數字整段保留或丟掉，詳細頁與匯出共用（`a9ed33c`、`97b502b`、`a40deb0`，merge `055ad4c`） | 完成 |
| `GET /api/activity?before_id=<超大數字>` 回 500；`after_id`、`Last-Event-ID` 可能同類 | 完成：同規則 422，無效 `Last-Event-ID` 忽略（`f47cc21`，merge `055ad4c`） | 完成 |
| `client_ip` 只讀第一行 X-Forwarded-For；代理若另加一行而不是接在後面，用戶端偽造的值可能被採用 | 完成：實測 Agent37 代理不設 X-Forwarded-For（用戶端帶的原樣傳入）、會覆蓋 X-Real-IP。改成只讀可信代理的 X-Real-IP，X-Forwarded-For 一律不讀；`MIR_DEBUG_LOGIN_IP` 除錯日誌；部署文件第 9 節驗收步驟（`b96f0e5`、`ed34ff2`，已 merge 進 main） | 使用者照部署文件第 9 節驗收通過才設 `TRUSTED_PROXIES` |
| 寫入 API 沒登入但 body 壞掉時回 422／400，不是 401；沒有 body 大小上限 | 不會寫入資料；大小上限要看代理設定 | 部署時確認代理的上限，s23 前再評估 |
| PDF 子程序沒有作業系統層級的記憶體上限 | 完成（s23 R1，merge `ddb828f`）：Linux 用 `resource.setrlimit` 1,024 MB（`config/extract.toml`），Windows 不設；原本靠解壓上限與逾時 | 部署到 Linux 後可用 `resource` 設上限，s23 排程時評估 |
| 檢查備註的「重寫失敗：{例外訊息}」沒有長度限制，例外訊息可能帶一小段模型輸出（推測，未驗證） | 未處理 | 待使用者決定 |
| AI 寫的摘要、重點、讀者理由不計入每篇原文上限；匯出 zip 沒有總量上限 | 未處理；引用句已截短且不切在數字中間 | 待使用者決定 |
| AI 引用句在原文找不到時改搜數字本身（`e3268e2`），只比對數字、不比單位（「3.5%」會配到「3.5 million」） | 使用者同意改搜數字；不比單位是審查發現，畫面會顯示找到的句子 | 待使用者決定是否要比單位 |
| 報告詳細頁：`cited_numbers` 的 number 不是文字（例如 null、5）時回 500；只有手改資料庫才會發生（summarize.py 一律存文字），匯出不受影響 | 未處理，有紀錄、沒洩漏 | 視需要 |
| 「最近的報告」篩選：幾毫秒內連改兩個條件（例如網域框打字後馬上點勾選框），前一個條件會遺失（react-router 用 startTransition 延後重畫，s17 就有）；這也是 `reports.spec.ts:46` 在 Chromium 偶發失敗的原因 | 完成（2026-11-30）：BrowserRouter `useTransitions={false}`，見下方「上線前加固」 | 完成 |
| 伺服器：`deploy/run.sh`、`post-restart.sh` 不檢查安裝完成標記（`.venv/mir-installed`），套件裝到一半時手動啟動會用不完整的套件；部署文件貼上的步驟有擋 | 未處理（審查備註） | 視需要 |
| 伺服器：舊程式資料夾與資料庫備份（`~/mir-old-*`、`~/mir-bad-*`、`~/mir-db-backups/`、`*.before-migrate-*.db`）不會自動刪除 | 刻意保留；上線後留意沙盒空間 | s26 上線後 |
| `tests/test_deploy_bundle.py` 審查時 9 次失敗 1 次（剛跑完部署包驗證之後），沒留下測試名稱，之後 8 次重跑都過 | 未重現；再發生時記下測試名稱 | 視需要 |

## 上線前加固

| 項目 | 狀態 | 負責人 | commit | 要求 |
|---|---|---|---|---|
| s17 篩選時間差（BrowserRouter 改成不延後重畫，`web/src/main.tsx`） | 完成 | Claude | （見本次 commit） | `useTransitions={false}`；新 e2e「網域框打字後馬上點勾選框」修前 6/6 失敗、修後 10/10 通過（Chromium、WebKit）；reviewer 審查沒有阻擋。原要求：在 V2（12 月 client 實測）之前完成；補「網域框打字後 0ms 點勾選框」的 e2e、跑全部測試、經 reviewer 審 |
| s21 前端剩下的 low（最後審查 PASS，2026-11-30）：同一秒兩次存檔可能短暫顯示舊值（`updated_at` 只到秒）；背景重抓沒有逾時；存檔中按下一頁可能漏一篇；重複的失敗提示可能被較舊的成功清掉；後端 `updated_at` 在拿寫入鎖之前取時間 | 完成（2026-12-01，使用者決定修） | s21-low-back（項目 1、2，後端）；s21-low-front（項目 3–5，前端）；Sonnet；reviewer 兩輪 PASS | `f243f8c`、`850de45`、`a7c2c4d`，merge `c06d270` | 後端：先拿寫入鎖才取時間；挑選狀態 `updated_at` 到毫秒。前端：背景重抓 15 秒逾時、存檔與確認 30 秒逾時（舊版 Safari 也會停）；存檔中按下一頁先重抓同一頁；遺失回應的存檔即使列已離開也會確認；重複失敗提示換新編號並移到最後。main：pytest 1463、Vitest 314、build、e2e 19+1 skip |
| s21 剩下（審查 low，2026-12-01）：列已離開畫面時，存檔回應遺失**而且**確認也失敗，清單不會重抓，下一頁可能漏一篇（有「未確認」提示與 console.error）；分頁測試用固定 60 ms 等待，慢機器可能偶發失敗 | 不修（要連續兩次請求失敗才發生） | 未指定 | | 再遇到再處理 |
| 多帳號支援（目前後端只有一組 `MIR_ADMIN_*` 帳號；首次上線只設 client 一個帳號，使用者驗收用同一組） | 待決定 | 未指定 | | 等使用者取得 client 對使用人數的回覆後再決定要不要做；若要做，先寫計畫、經使用者核准 |
