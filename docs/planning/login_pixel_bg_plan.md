# 登入頁像素風流動背景

## Context
使用者要在登入頁加一個「像素風流動動態背景」：只改前端、不碰登入邏輯。一條細亮曲線加一條銀灰綢緞帶，從左下往右上緩慢流動；灰階 5 階，用 4x4 Bayer 抖動做出漸層。
已決定（2026-12-08）：
- 底色照 UI 規範用 `#1C1C1B`，不用 `#0b0b0c`。
- 計畫存到 `docs/planning/login_pixel_bg_plan.md`。

和使用者貼的規格不一樣的實際數字：Vitest 現在 830 個（不是 93）；e2e 155 過 1 略過（不是 9 過 1 略過）。很多 e2e 都先經過登入頁，全部重跑就等於驗登入流程。

## 改的檔案（3 個程式檔）
1. **新增 `web/src/components/PixelFlowBackground.tsx`**
   - `<canvas aria-hidden="true">`，class：`pointer-events-none fixed inset-0 -z-10 h-full w-full [image-rendering:pixelated]`（用 Tailwind，不寫行內 style，CSP 不受影響）。
   - 內部解析度 `ceil(innerWidth/CELL)` × `ceil(innerHeight/CELL)`，`CELL = 6`。
   - 每格算亮度 L（0–1）：
     - 先用幾個 sin 扭曲座標（domain warp），再算到中線 `c(x)` 的距離 d；中線從左下到右上。
     - 綢緞帶用寬的 `1/(1+k·d²)`，細亮線用窄的同一個式子。
     - 只跟列或欄有關的 sin，每格畫面先算成陣列，每個像素只剩加減乘除。
   - 5 階灰：從 `#1C1C1B` 一路到銀灰，最亮的一階給細線。
     - 階數 = `min(4, floor(L·4 + bayer[y&3][x&3]/16))`。
     - 寫進 `ImageData` 的 `Uint32Array` 視圖，再 `putImageData`。
   - 動畫迴圈：
     - 用 `requestAnimationFrame`，間隔不到 1000/24 ms 就跳過這次不畫；時間參數慢慢往前推。
     - 每畫一格把花的毫秒數寫到 `canvas.dataset.frameMs`，給效能量測讀。
   - 暫停與恢復：`visibilitychange` 時，分頁隱藏就 `cancelAnimationFrame`，回到分頁再接著跑。
   - 減少動態：`matchMedia("(prefers-reduced-motion: reduce)")` 為真時只畫一張，不開 rAF。
   - 視窗縮放：`resize` 等 150 ms 沒再變（debounce）才重算尺寸並重畫；減少動態時也一樣重畫一張靜態畫面。
   - 卸載時：`cancelAnimationFrame`、`clearTimeout`、移除 resize 和 visibilitychange 監聽。
   - `getContext` 回 null 時什麼都不做（jsdom 沒有 canvas）。
2. **改 `web/src/pages/LoginPage.tsx`**（只動畫面，不動 submit 和 auth）
   - `<main>` 加 `relative isolate`，裡面第一個子元素放 `<PixelFlowBackground />`；`isolate` 讓 `-z-10` 停在 main 自己的圖層，不會跑到 body 底色後面。
   - `<form>` 加 `relative`。卡片本來就是不透明的 `bg-surface #232322`，文字對比不變。
3. **新增 `web/src/components/PixelFlowBackground.test.tsx`**（Vitest，假的 `getContext`、`matchMedia`、rAF spy）
   - (a) 畫出 `canvas[aria-hidden="true"]`，而且帶 `pointer-events-none`。
   - (b) 減少動態：rAF 沒被呼叫；`putImageData` 只呼叫 1 次（靜態畫面）。
   - (c) 一般模式：rAF 有被呼叫；卸載後 `cancelAnimationFrame` 收到最後一個 id；resize 監聽被移除。
   - (d) 灰階第一階等於 `index.css` 的 `--color-canvas`（`#1C1C1B`），避免和主題漂掉。

不加套件、不載圖片或字型、不發任何請求；不動後端、auth、其他頁面。

## 執行順序
1. 存計畫到 `docs/planning/login_pixel_bg_plan.md`。
2. 改動前先記一次金鑰掃描的基準：`scripts/bundle_tools.py` 的 `scan_tree()` 掃 `src`、`web/src`、`web/dist`、`scripts`、`deploy`、`config`。
3. 寫上面 3 個檔。
4. 驗證（下一節）；測試一個跑完再跑下一個。

## 驗證（每項附實際輸出）
1. `cd web; npm run build`：型別檢查和建置都通過。
2. `cd web; npm test`：全部通過，831 個以上（830 個加新的）。
3. `cd web; npm run e2e`：Chromium 加 WebKit 仍是 155 過 1 略過。
4. 效能與截圖：用一個臨時的 Playwright 腳本跑（不放進專案）。
   - 先 `npx vite preview` 開建置好的頁面；`/api/auth/me` 攔截成 401，所以不用開後端。
   - 視窗 1920x1080，取 2 秒內 `data-frame-ms` 的最大值和平均值，要小於 8 ms；超過就把 `CELL` 改成 8 再量並回報。
   - 一般截圖一張；`reducedMotion: "reduce"` 的靜態截圖一張，都存在暫存資料夾。
   - 跑完停掉 preview，並確認沒有殘留的 node 行程。
5. 改動後重跑同一個 `scan_tree()`：完整 key 樣式 0 筆、裸前綴只在 `src/mir/db.py` 那兩行，結果和基準相同。

## 停下來問使用者的情況
需要改登入邏輯或後端、超過 3 個程式檔、要加套件、效能在 `CELL=8` 仍超過 8 ms、既有測試變紅且原因不明。

## 完成紀錄（2026-12-08）
- 新增 `web/src/components/PixelFlowBackground.tsx`、`PixelFlowBackground.test.tsx`；`LoginPage.tsx` 只加 `relative isolate` 與元件。
- build 通過；Vitest 834 過 1 略過；e2e 155 過 1 略過（和改前相同）。
- 1920x1080：內部 320x180，每格畫面最多 1.00 ms、平均 0.46 ms；格子維持 6。
- 減少動態：隔 0.8 秒拍兩張，畫面相同。
- 金鑰掃描：完整 key 樣式 0 筆；裸前綴只在 `src/mir/db.py` 兩行，和改前相同。
- 已知：jsdom 沒有 canvas，渲染登入頁的單元測試會印「Not implemented: getContext」，元件不畫，不影響結果。
