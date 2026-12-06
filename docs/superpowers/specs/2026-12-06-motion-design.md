# 動態設計（motion design）設計文件

日期：2026-12-06　　驗收例子：`docs/features/motion.feature`（M-01–M-16）　　套件：`motion` 15.0.1（motion.dev）

## 1. 目的與使用者的決定

- 目的（使用者原話）：client 每天用時「會有質感」，「也讓 client 很明顯知道他做了這些是有成功的」。
- 使用者決定：
  1. 每個成功的動作同時有 A 原地回饋（勾）和 B 右下角通知。
  2. 連續成功合併成一張通知，數字往上加（「已採用 3 篇」）。
  3. 參考 buck.co。
  4. 套件用 motion.dev。
  5. 計畫、實作、部署交給 Claude 自己做，不做並排樣張。
- 從 buck.co 借的：快進慢停的曲線（expo-out）、標題從下方遮罩滑上來、動作短而確定。
- 不借的：自訂游標、捲動劫持、大型影片、大面積動畫。這些和「低調、克制」不合，也不利於易用性。

## 2. 做法的選擇

- A 只做原地回饋：常會漏看，而使用者要「明顯」。
- B 只做通知：挑選頁一次點幾十下，通知會一直跳。
- A＋B，加上合併：這是使用者的選擇。同一種成功合併成一張，避免畫面被通知塞滿。

## 3. 規則

- 時間一律 0.15、0.2 或 0.25 秒；曲線一律 `[0.16, 1, 0.3, 1]`。數值都在 `web/src/lib/motion.ts`，CSS 的 `--animate-fade-in` 和它一致。
  - 例外：勾會停留 1.5 秒。淡入和淡出各 0.2 秒，中間是「停著」，不算動態。
- 簡單的一次性淡入用 CSS（`FADE_IN`、ALERT），現有的 reduced-motion CSS 規則會關掉它。
- 通知、勾、依序出現、數字切換用 Motion 的 `m.*`。
  - `App.tsx` 用 `LazyMotion features={domAnimation} strict` 和 `MotionConfig reducedMotion="user"`：減少動態時關掉位移和縮放，保留淡入淡出，所以通知照樣出現。
- 功能包和頁面一起載入，沒有用動態 import。原因：內容一開始是透明度 0，如果第二個檔案載入失敗，畫面會一直是空的。代價是 JS 的 gzip 從 115 kB 變成 172 kB。
- CSP 不放寬：
  - 不用 `AnimatePresence mode="popLayout"` 和 AnimateView。這兩個會插入 `<style>`，`motion.test.ts` 會擋。
  - Motion 的樣式都是用 JS 直接寫到元素上（CSSOM），不受 `style-src` 限制。
- 顏色：勾和通知用 fg 色，不用鼠尾草綠（綠色只給「相關度 高」）。不用大陰影，不用膠囊形。
- 失敗不跳通知。原本的錯誤提示加淡入，不加搖晃。

## 4. 元件

- `lib/toasts.tsx`：`ToastProvider`、`useToasts().success(kind, params)`。
  - kind 共 16 種，文字都在 i18n 的 `toast.*`，合併時用 `toast.*_n` 並帶 `{n}`。
  - 3 秒後消失；滑鼠停在上面時暫停；點一下關閉；最多同時 3 張。
  - 外框是 `role="region"` 加 `aria-live="polite"`，不用 `role="status"`，避免和頁面原本的狀態列重複。
- 位置：桌機在右下；窄於 768px 時在頁首下方置中，避開即時動態頁底部置中的「新紀錄」按鈕。新的通知放在最靠邊的位置，舊的離開時其他通知不會移動。
- `components/SavedTick.tsx`：每次 `signal` 加 1，就用一段 keyframes 讓勾出現、停留、淡出，不用計時器。勾固定佔 16px，旁邊的控制項不會移動。
- `components/PageTitle.tsx`：取代各頁的 `<h1 className={PAGE_TITLE}>`。
- 換頁：`Layout.tsx` 用 `m.div key={pathname}`，只做進場、沒有退場；網址只改查詢參數時不重播。
- 挑選頁卡片：外面多包一層負責依序淡入（前 10 張，每張間隔 0.02 秒），卡片本身的 `FADED` 透明度 class 不會被行內樣式蓋掉；淡化本身是 CSS 0.2 秒過渡。
- 數字列：數字改變時，新數字淡入、往上移 3px；文字立刻就是對的。

## 5. 成功點

| 動作 | 通知 kind | 勾的位置 |
|------|-----------|----------|
| 採用／不採用／未決定（含存檔晚到、斷線後確認已存） | adopt、reject、undecided | 決定按鈕旁 |
| 文件庫、子資料夾 | classify | 選單旁 |
| 匯出 | export（`{count}`）／downloaded | 匯出按鈕旁 |
| 電子報產生、儲存、複製、下載 | newsletter_generated（`{reader}`）、newsletter_saved、copied、downloaded | 該份按鈕列尾 |
| 設定儲存、立即執行 | settings_saved、run_started | 按鈕旁 |
| 上傳 | upload_started（頁面已離開也會跳） | 上傳按鈕旁 |
| 英文版 | english_ready | 沒有勾（英文內容淡入） |
| 登入、登出、切換語言 | signed_in、signed_out、language | 沒有勾（會換頁） |

## 6. 測試對照

| 情境 | 測試 |
|------|------|
| M-01 | `lib/toasts.test.tsx`、`components/CurationControls.motion.test.tsx`、`components/motionParts.test.tsx` |
| M-02 | `toasts.test.tsx`、`e2e/motion.spec.ts`（連按 3 篇） |
| M-03、M-04 | `toasts.test.tsx`（假計時器） |
| M-05 | `CurationControls.motion.test.tsx` |
| M-06 | 各頁的 motion describe（設定、匯出、電子報、上傳、登入、登出、英文版、挑選） |
| M-07 | `ExportButton.test.tsx`、`toasts.test.tsx` |
| M-08 | `NewsletterPage.test.tsx` |
| M-09 | `SettingsPage.test.tsx`、`e2e/motion.spec.ts` |
| M-10 | `UploadPage.test.tsx` |
| M-11 | `ReportDetailPage.test.tsx`、`LoginPage.test.tsx`、`auth.test.tsx`、`SettingsPage.test.tsx` |
| M-12 | `e2e/motion.spec.ts`（`emulateMedia reducedMotion`） |
| M-13 | `toasts.test.tsx`、`e2e/motion.spec.ts`（375px） |
| M-14 | `toasts.test.tsx` |
| M-15 | `motion.test.ts`（不插 `<style>`）、`scripts/verify_csp_browser.mjs` 的 M-15 步驟（真的 CSP） |
| M-16 | `motion.test.ts`、`motionParts.test.tsx`、`test/motionScenarios.test.ts` |

## 7. 完成紀錄

- 2026-12-07 凌晨完成並部署到 Agent37（main `f04d6ef`）。commit：`443d156`（功能）、`f2d43fa`（review 修正）、`f04d6ef`（文件）。
- reviewer（Sonnet）兩輪：第一輪中 2 個（斷線後確認已存檔沒有通知、沒有測試），低 8 個；修好後 APPROVE。
- 修正時發現：減少動態時，通知第一格仍畫在 8px 低處再跳到定位。改用 `useStart()` 去掉起點位移；e2e M-12 用 MutationObserver 記下插入當下的 transform 來證明。
- 測試：Vitest 830 過 1 跳過、build、e2e 155 過（兩個瀏覽器）、pytest 2496 過 2 跳過、部署包驗證 624 項（含 M-15 真的 CSP）。
- 本機用 Playwright 截圖看過：挑選頁連按 3 篇採用，卡片旁有勾，右下角一張「已採用 3 篇」。
- 已知限制：
  - 通知裡的讀者名稱在通知出現的 3 秒內切換語言時不會跟著換。
  - 版面在網站開著時才打開「減少動態」，換頁的 4px 第一格要重新整理後才會消失。
  - 通知不能用鍵盤關閉（3 秒後自動消失，資訊在原地仍看得到）。
