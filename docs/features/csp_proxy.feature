# language: zh-TW
# 公開網址的 CSP 被代理換掉（2026-12-06 發現；使用者同意做法，照 AI x BDD）
# Agent37 的代理把公開網址回應的 Content-Security-Policy 換成 `frame-ancestors *`，其他安全標頭照常傳出。
# 做法：伺服器把 CSP（除了 frame-ancestors）也放進網頁的 <meta>；被別的網站嵌入時不顯示內容。
# 測試名稱帶情境編號（pytest: test_c01_...；Vitest、Playwright: "C-01 ..."；verify_csp_browser.mjs: 段落標記 "C-04"）。
# tests/test_csp_coverage.py 檢查每個編號都有對應的測試。
# 資安審查（2026-12-06）提醒：登入 cookie 的 SameSite=Strict 是看「同一個網站」（註冊網域），不是完全同一個主機名稱。
# 如果 Agent37 讓不同客戶共用一個不在公共後綴清單上的上層網域，別的客戶網站算同網站、可帶著 cookie 嵌入本站；
# 所以 C-06 的防嵌入（程式自己檢查）是主要防線，cookie 只是第二層。

功能: 代理換掉 CSP 標頭時，網頁仍受 CSP 保護，也不能被嵌入

  場景: C-01 正式模式的網頁帶有 CSP meta
    假如 伺服器以正式模式（MIR_WEB_DIST）提供網頁
    當 我打開「/」、「/curate」或「/reports/1」
    那麼 HTML 裡剛好有一個 <meta http-equiv="Content-Security-Policy">
    而且 它的規則和伺服器的 CSP 標頭相同，只是沒有 frame-ancestors（放在 meta 裡瀏覽器會忽略並警告）
    而且 它在 <meta charset> 之後、第一個 <script> 與 <link> 之前

  場景: C-02 伺服器的 CSP 標頭不變
    當 我直接連到伺服器打開網頁
    那麼 回應的 CSP 標頭仍有 frame-ancestors 'none'
    而且 沒有 unsafe、*、http

  場景: C-03 建置檔不對時拒絕啟動
    假如 建置檔的 index.html 沒有 <meta charset>，或已經有一個 CSP meta
    當 我啟動伺服器
    那麼 伺服器拒絕啟動，訊息說明是 MIR_WEB_DIST 的 index.html 有問題
    而且 不會插入兩份 meta，也不會插在錯的位置

  場景: C-04 代理把 CSP 標頭換成 frame-ancestors * 時仍受保護
    假如 代理把網頁回應的 CSP 標頭換成「frame-ancestors *」（測試時由瀏覽器攔截改寫來模擬）
    當 我登入並打開報告詳細、即時動態、挑選頁
    那麼 畫面、樣式、字型都正常，沒有 CSP 違規，主控台沒有錯誤
    而且 頁面裡另外插入的一段行內程式不會執行，會觸發 script-src 違規

  場景: C-05 開發模式不受影響
    那麼 開發用的 web/index.html 原始檔沒有 CSP meta（npm run dev 的 Vite 會插入行內程式）

  場景: C-06 被別的網站嵌入時不顯示內容
    假如 別的網站用 iframe 嵌入本站任何一頁
    那麼 畫面只顯示「這個頁面不能嵌入其他網站。」和一個用新分頁開啟本網址的連結
    而且 不顯示登入表單或其他內容
    而且 不送出任何 /api/ 請求

  場景: C-07 直接開啟時照常顯示
    當 我直接在瀏覽器打開本站（不是被嵌入）
    那麼 登入頁與登入後的挑選頁照常顯示，沒有「不能嵌入」的提示

  場景: C-08 讀不到上層視窗時當成被嵌入
    假如 瀏覽器不讓網頁讀取 window.top（讀取時丟出例外）
    那麼 當成被嵌入，照 C-06 顯示
