# 部署到 Agent37 的步驟

這份文件前半是「首次上線清單」：第 0 到 10 節，從「在自己電腦打包」做到「在伺服器驗收」。
第 11 節是之後更新版本、退回上一版。第 12 節是換密碼。

## 怎麼用這份清單

照節次順序做。每一個步驟開頭都寫了誰做，做完打勾。

| 誰 | 做什麼 | 不做什麼 |
| --- | --- | --- |
| **使用者** | 所有動手的事：在電腦和伺服器打指令、在平台上設定、打密碼、驗收 | 不把下面的秘密交給任何 AI |
| **Claude 聊天** | 解釋步驟和指令、回答問題、幫忙看懂不含秘密的錯誤訊息 | 不操作電腦和伺服器，不看任何秘密 |

秘密是指：密碼、`.env` 的內容、`hash-password` 印出的三行、登入 cookie、API key。

- **明文密碼只有使用者看得到。** 它不經過 Claude 或任何 AI，不寫進任何檔案、紀錄、log 或 commit
  （Git 的提交）。Claude 永遠看不到它。帳號什麼時候交給 client，看第 10 節最後一項。
- 秘密不要貼到任何 AI 聊天（包含 Claude 聊天），不要寫進檔案、筆記、紀錄、log 或 commit。
  唯一的例外是第 5 和第 12 節：`hash-password` 印出的那三行要貼進伺服器的 `.env`。明文密碼不在那三行裡。
- 要問 Claude 聊天時，只貼錯誤訊息。貼之前自己看過一次，也不要附上有秘密的截圖。
- 有問題截圖回報，不要自己判斷。文件寫明「看到什麼就照哪一節做」的地方才照做。
  截圖不要拍到秘密。

### 首次上線總表

| 順序 | 誰做 | 做什麼 | 在哪一節 |
| --- | --- | --- | --- |
| 1 | 使用者 | 在自己的電腦打包 | 第 1 節 |
| 2 | 使用者 | 建立執行個體，記下平台給的公開網址 | 第 0、2 節 |
| 3 | 使用者 | 上傳打包檔，解壓到 `~/mir` | 第 3 節 |
| 4 | 使用者 | 建立虛擬環境，安裝套件 | 第 4 節 |
| 5 | 使用者 | 在自己的電腦產生登入用的三行，填伺服器的 `.env` | 第 5 節 |
| 6 | 使用者 | 啟動，在伺服器上檢查 | 第 6 節 |
| 7 | 使用者 | 設定開機自動啟動，連跑兩次確認只有一個伺服器 | 第 7 節 |
| 8 | 使用者 | 確認公開網址和 HTTPS | 第 8 節 |
| 9 | 使用者 | 確認來源 IP | 第 9 節 |
| 10 | 使用者 | 驗收 | 第 10 節 |

任何一步看不懂都可以問 Claude 聊天（照上面的規則，不貼秘密）。

幾個名詞：

- 打包檔（bundle）：一個壓縮檔 `mir-bundle.tar.gz`，伺服器需要的東西都在裡面。
- 虛擬環境：Python 專用的套件資料夾（`.venv`），不影響伺服器上的其他程式。
- HTTPS：加密的網址（`https://` 開頭）。登入密碼只能走 HTTPS。
- 反向代理：擋在伺服器前面、代收網路連線再轉進來的程式。雲端平台常常有。

標「部署時確認」的地方，是 Agent37 的做法目前不知道。到時候看平台說明，不要用猜的。

標「s23 決定」的地方，到 s23 才決定，這份文件先不處理。

## 0. 部署時要先確認的事

- [ ] **使用者**：建立伺服器前後，把下面的答案記下來。看不懂的項目可以問 Claude 聊天。

| 要確認的事 | 為什麼 | 狀態 |
| --- | --- | --- |
| 怎麼建立執行個體（instance，就是雲端上的一台機器） | 第 2 節 | 部署時確認 |
| 作業系統是不是 Linux、Python 版本 | 套件版本是在 Python 3.14 測的 | 部署時確認 |
| 檔案怎麼上傳（網頁上傳、`scp` 或其他） | 第 3 節 | 部署時確認 |
| 公開網址怎麼設定、要開哪個連接埠（本系統用 8000） | 第 8 節 | 部署時確認 |
| 公開網址是不是自動有 HTTPS | 沒有 HTTPS 就不能上線 | 部署時確認 |
| 任何人拿到網址都能連到，還是平台另外有存取限制 | 沒有的話，只靠本系統的登入保護 | 部署時確認 |
| 開機時怎麼自動執行指令 | 第 7 節 | 部署時確認 |
| 沙盒閒置時會不會休眠或清掉檔案 | 資料庫存在 `~/mir/data/` | 部署時確認 |
| 平台會不會切斷長時間的連線，或把回應先存起來才送出 | 會影響「即時動態」 | 部署時確認 |

## 1. 在自己的 Windows 電腦打包

- [ ] **使用者**：做完打包前的三件事，執行打包指令，看到「完成」。

打包前：

1. 程式的變更都已經 commit。有沒 commit 的變更時，打包腳本會停下來。
2. 關掉正在跑的前端開發伺服器（`npm run dev`）。打包會重裝前端套件，檔案被占用會失敗。
3. `web/` 資料夾裡不能有 `.env` 開頭的檔案。

打包檔有兩種：

| 用途 | 指令多給什麼 | 產生的檔案 | 裡面有沒有資料庫 |
| --- | --- | --- | --- |
| 第一次上線（這一節到第 10 節） | `-DbPath` | `dist\mir-bundle.tar.gz` | 有，完整的資料庫 |
| 之後更新版本（第 11 節） | `-CodeOnly` | `dist\mir-update.tar.gz` | 沒有 |

第一次上線：在專案根目錄開 PowerShell，執行：

```powershell
powershell -ExecutionPolicy Bypass -File scripts\make_deploy_bundle.ps1 -DbPath .\mir.db -KeywordsPath "data\MIR_報告關鍵字清單_v1.xlsx"
```

注意：電腦上真正的資料庫是**專案根目錄的 `mir.db`**，不是 `data\mir.db`。
`-DbPath` 和 `-KeywordsPath` 沒有預設值，一定要自己指定。

- 資料庫：打包腳本只讀 `mir.db`，用 SQLite 的備份功能做一份複本放進打包檔（名字是 `data/mir.db`），
  並檢查複本沒有損壞。`mir.db` 的內容和修改時間不會變。讀取時 SQLite 可能在旁邊建立
  `mir.db-wal`、`mir.db-shm` 兩個輔助檔，這是正常的，不用管。
- 資料庫升級：打包腳本會把**複本**升級到目前程式需要的結構（執行 `python -m mir.api migrate`）。
  所以第一次上線的打包檔裡，資料庫已經是升級好的，伺服器上不用再升級。`mir.db` 本身不會被升級。
  打包時畫面會印出升級訊息，裡面的「資料庫」和「升級前的備份」都在暫存資料夾，打包完就刪掉，
  不會進打包檔。升級失敗時打包失敗。
- 關鍵字清單：Excel **不會**放到伺服器。打包腳本只從裡面取出啟用主題的編號和中文名稱，
  寫成 `data/topic_names.json`。其他內容（關鍵字、排除詞、優先級、備註等）都不會進打包檔。
  啟用的主題沒有中文名稱時，打包會失敗並列出編號。

成功時最後會印出「完成」和檔案位置。
失敗時會印出「打包失敗」和原因，而且不會留下打包檔。

打包檔裡有什麼：

- 有：Git 裡目前版本的程式（含 `README.md`、`.env.example`）、剛建置好的網頁（`web/dist/`）、
  主題名稱（`data/topic_names.json`）、資料庫複本（`data/mir.db`，只有第一次上線的打包檔有）、
  `run.sh`、`post-restart.sh`、`.env.server.example`、`BUNDLE_INFO.txt`（版本和打包時間）。
- 沒有：`.env`、登入資料庫、其他資料庫、關鍵字清單 Excel、`uploads/`、`output/`、`data/backups/`、
  整個 `docs/` 資料夾（包含這份部署文件，請在電腦上看）、測試程式（`tests/`）、`CLAUDE.md`。
  伺服器用不到它們。要排除哪些 Git 檔案，寫在 `scripts\make_deploy_bundle.ps1` 的 `$ExcludeFromBundle`。

打包最後會掃描有沒有像 API key 的字串，包含資料庫裡的每一個文字欄位。
掃到就打包失敗，畫面只寫出位置，不會印出內容。如果位置在資料庫裡（例如某篇文章剛好有類似的字串），
不要自己改檢查規則，把訊息回報。

打包檔裡有報告資料庫。只上傳到自己的伺服器，不要寄給別人，不要放上 GitHub。

想先確認打包流程是好的，可以執行下面的指令。它只用假資料，會下載 Python 套件，最後自己清掉暫存檔。
執行前要先 commit。測「有沒 commit 的變更要停下來」時，它改的是暫存資料夾裡的程式複本，不會動你的檔案。

```powershell
.\.venv\Scripts\python.exe scripts\verify_deploy_bundle.py
```

## 2. 建立執行個體

- [ ] **使用者**：在 Agent37 建立執行個體。怎麼建立：部署時確認。
- [ ] **使用者**：找出平台給的公開網址（像 `https://xxx.agent37.example`）並記下來，第 5 節要用。
  在哪裡看：部署時確認。如果要等伺服器啟動後才有網址，第 5 節的 `MIR_ALLOWED_ORIGINS` 先留空，
  拿到網址後照第 9.1 節補上。
- [ ] **使用者**：在伺服器檢查環境。

建好後，在伺服器的終端機（輸入指令的視窗）執行：

```sh
uname -a            # 應該看到 Linux
python3 --version   # 建議 3.14，和開發電腦一樣
echo $HOME          # 家目錄，下面的 ~ 就是它
df -h ~             # 磁碟剩餘空間
```

如果 Python 不是 3.14：套件版本只在 3.14 測過。能安裝 3.14 就裝（怎麼裝：部署時確認）。
如果只能用其他版本，第 4 節安裝套件有任何錯誤就停下來回報，不要自己改版本號。

## 3. 上傳並解壓到 ~/mir

- [ ] **使用者**：上傳打包檔。
- [ ] **使用者**：貼解壓那一段，看到「解壓完成」。
- [ ] **使用者**：檢查解壓出來的檔案。

把 `mir-bundle.tar.gz` 上傳到伺服器的家目錄。上傳方式：部署時確認。
如果平台支援 SSH，在 Windows PowerShell 的指令像這樣（帳號和主機換成平台給的）：

```powershell
scp dist\mir-bundle.tar.gz 帳號@主機:~/
```

把下面這一段**整段**貼到伺服器的終端機。`~/mir` 已經存在時，它會停下來，不解壓，
避免第一次安裝用的打包檔蓋掉伺服器的資料庫。

```sh
if [ -e ~/mir ]; then
    echo "停止：~/mir 已經存在，沒有解壓。改看第 11 節「更新版本」。"
elif [ ! -f ~/mir-bundle.tar.gz ]; then
    echo "停止：家目錄裡沒有 mir-bundle.tar.gz，先上傳。"
else
    mkdir ~/mir && tar -xzf ~/mir-bundle.tar.gz -C ~/mir && echo "解壓完成"
fi
```

看到「解壓完成」才繼續：

```sh
cd ~/mir
cat BUNDLE_INFO.txt              # 看版本
ls -l run.sh post-restart.sh     # 開頭應該是 -rwxr-xr-x
ls -l data/                      # 應該有 mir.db 和 topic_names.json
```

如果出現「停止」以外的錯誤（例如解壓到一半失敗），不要自己重來，先回報。

## 4. 建立虛擬環境

- [ ] **使用者**：貼下面整段，建立虛擬環境並安裝套件，看到「套件安裝完成」。

```sh
cd ~/mir
uv python install 3.14
"$(uv python find 3.14)" -m venv .venv
rm -f .venv/mir-installed
.venv/bin/python -m pip install -r requirements.txt && touch .venv/mir-installed && echo "套件安裝完成"
```

Agent37 的系統 Python 是 3.11（`python3`），套件是在 3.14 測的，所以用平台內建的 `uv`（`/usr/local/bin/uv`）
裝 3.14 再建虛擬環境。不要改回 `python3 -m venv`。

安裝要幾分鐘。看到最後一行「套件安裝完成」才繼續；有 `ERROR` 時不會出現這行。

`.venv/mir-installed` 是一個空檔案，意思是「套件裝完了」。更新和退回時（第 11 節）靠它分辨
裝到一半的版本，所以安裝套件請用上面整段指令，不要只打 `pip install`，也不要自己建這個檔案。

如果第二行出現 `ensurepip is not available`，代表伺服器缺少建立虛擬環境的系統套件。
怎麼安裝：部署時確認。

## 5. 填寫 .env

`.env` 是伺服器的設定檔，裡面有登入資料。不要傳給別人，不要貼到任何聊天室。

### 5.1 登入帳號（在自己的電腦產生）

目前系統**只支援一個帳號**。第一次上線只開一個帳號，給 client 用；使用者驗收（第 10 節）
也用這同一個帳號。多個帳號以後再做。

密碼雜湊是把密碼算成一串無法還原的字。pepper 是一串隨機字，用來保護登入狀態。

> **明文密碼只有使用者看得到。它不經過 Claude 或任何 AI。**
> **不寫進任何檔案、紀錄、log 或 commit，也不貼到聊天或筆記。Claude 永遠看不到它。**
> **伺服器的 `.env` 只放 `hash-password` 印出的三行（帳號、密碼雜湊、pepper），裡面沒有明文密碼。**

- [ ] **使用者**：決定一個帳號名稱（不能有空白或單引號）和一個新密碼（至少 12 個字元，
  不要和其他地方相同）。
- [ ] **使用者**：在**自己的電腦**，自己打開一個 PowerShell，到專案根目錄執行下面兩行。
  **不要**在 Claude Code 或任何 AI 工具裡執行，也不要請它代跑。

  ```powershell
  $env:PYTHONPATH="src"
  .\.venv\Scripts\python.exe -m mir.api hash-password
  ```

- [ ] **使用者**：照畫面輸入帳號，再輸入密碼兩次。**打密碼時畫面不會顯示任何字**，這是正常的，
  打完按 Enter。它會印出三行：

  ```text
  MIR_ADMIN_USERNAME='...'
  MIR_ADMIN_PASSWORD_HASH='...'
  MIR_SESSION_PEPPER='...'
  ```

  這個指令只把三行印在畫面上，不會改任何檔案。電腦上原本的 `.env` 不用動。
  畫面上提到「專案根目錄的 .env」是給本機開發用的；這次要貼到**伺服器**的 `.env`（第 5.2 節）。
  PowerShell 視窗先不要關。這三行也是秘密：不要截圖，不要貼到聊天室，不要另外存成檔案。

這個帳號是給 client 用的。驗收全部通過後才交給 client（第 10 節最後一項）。
以後要換密碼：照第 12 節。

### 5.2 建立 .env 並貼上三行

- [ ] **使用者**：在伺服器從範本複製一份。

  ```sh
  cd ~/mir
  cp .env.server.example .env
  chmod 600 .env                   # 只有自己的帳號讀得到
  ```

- [ ] **使用者**：打開編輯器。沒有 `nano` 就用平台提供的檔案編輯器。

  ```sh
  nano .env
  ```

- [ ] **使用者**：用第 5.1 節印出的三行，取代檔案裡同名的三行。**單引號要保留。**
  貼完就關掉電腦上那個 PowerShell 視窗。
- [ ] **使用者**：照第 5.3 節看過每一個欄位，填上 `MIR_ALLOWED_ORIGINS`，存檔離開。

### 5.3 每一個欄位

`.env` 一共 12 個欄位。「保持原樣」是指範本已經寫好，不要動。

| 欄位 | 是什麼 | 首次上線怎麼填 |
| --- | --- | --- |
| `MIR_ADMIN_USERNAME` | 登入帳號 | 第 5.1 節的第 1 行。沒填，伺服器不啟動 |
| `MIR_ADMIN_PASSWORD_HASH` | 密碼雜湊，不是密碼本身 | 第 5.1 節的第 2 行，單引號要保留。**不要把密碼打在這裡** |
| `MIR_SESSION_PEPPER` | 至少 32 個字元的隨機字，用來保護登入狀態 | 第 5.1 節的第 3 行。換掉會讓所有人重新登入 |
| `COOKIE_SECURE` | 登入 cookie 是不是只走 HTTPS | `true`，保持原樣。伺服器上不要改成 `false` |
| `DOCS_ENABLED` | 要不要開 API 說明頁（`/docs`） | `false`，保持原樣。不要清空：清空等於打開 |
| `MIR_DB_PATH` | 報告資料庫 | 保持原樣 `~/mir/data/mir.db`。檔案不在，伺服器不啟動 |
| `MIR_AUTH_DB_PATH` | 登入資料庫，伺服器自己建立 | 保持原樣 `~/mir/data/auth.db` |
| `TRUSTED_PROXIES` | 伺服器相信哪些代理帶來的 `X-Real-IP`（登入鎖定用的來源 IP） | 先留空。第 9 節驗收通過後才填 |
| `MIR_DEBUG_LOGIN_IP` | 登入失敗時在 `server.log` 印出計數用的 IP（除錯用） | `false`，保持原樣。只在第 9 節驗收時暫時改成 `true` |
| `MIR_ALLOWED_ORIGINS` | 除了主機名稱相同之外，另外允許登入和存檔的網址 | **填 Agent37 給的公開網址**，例如 `https://xxx.agent37.example`。看第 9.1 節 |
| `MIR_WEB_DIST` | 網頁檔案的資料夾 | 保持原樣 `~/mir/web/dist`。缺檔案，伺服器不啟動；清空則沒有網頁 |
| `MIR_TOPIC_NAMES` | 主題中文名稱的檔案 | 保持原樣 `~/mir/data/topic_names.json`。路徑錯或檔案壞，伺服器不啟動 |

路徑裡的 `~` 是「執行伺服器的那個帳號」的家目錄，帳號叫什麼都適用。
只要照第 3 節解壓到 `~/mir` 就不用改。開機指令（第 7 節）要用同一個帳號執行，
否則 `~` 會指到別的資料夾。

伺服器的 `.env` **不需要**放 Claude 或 Tavily 的 API key。儀表板不呼叫 AI，也不做搜尋。

### 5.4 檢查 .env

- [ ] **使用者**：在伺服器執行下面這行。它讀 `~/mir/.env`，只印出允許的網址，不印秘密。

  ```sh
  cd ~/mir && PYTHONPATH=src .venv/bin/python -c 'from mir.api.config import load_api_settings; print(load_api_settings().allowed_origins)'
  ```

  - 正確時印出：`('https://xxx.agent37.example',)`（是你的公開網址）。
  - 印出 `()`：`MIR_ALLOWED_ORIGINS` 是空的。
  - 最後一行有 `ApiConfigError`：那一行寫了哪個欄位有問題。照第 5.3 節改好，再執行一次。
  - 它檢查登入三行、兩個 true/false 欄位、來源和代理的格式、網頁資料夾、主題名稱檔。
    資料庫檔案在啟動時（第 6 節）才檢查。

## 6. 啟動並在伺服器上檢查

- [ ] **使用者**：啟動伺服器。

```sh
cd ~/mir
sh post-restart.sh
```

成功時會印出「伺服器在執行」和 PID（程式編號），通常幾秒就回來。
它每秒問一次 `http://127.0.0.1:8000/api/health`（伺服器的「還活著嗎」網址），最多等約 20 秒。
失敗時會印出原因和紀錄的最後 20 行。常見原因：

| 訊息 | 怎麼處理 |
| --- | --- |
| `登入設定不完整` | 第 5.1 節的三行沒有貼好 |
| `MIR_ALLOWED_ORIGINS 有看不懂的來源` | 只寫 `https://` 加主機名稱，不能有路徑或 `*`（第 9.1 節） |
| `TRUSTED_PROXIES 有看不懂的位址` | 只能寫 IP 或網段；不確定就先清空（第 9 節） |
| `找不到資料庫檔案` | `~/mir/data/mir.db` 不在。檢查是不是解壓到別的資料夾，或 `MIR_DB_PATH` 被改過 |
| `MIR_WEB_DIST ...` | 保持 `~/mir/web/dist`。資料夾裡缺檔案就重新上傳打包檔 |
| `MIR_TOPIC_NAMES ...` | 保持 `~/mir/data/topic_names.json`。檔案壞掉就重新打包 |
| `資料庫沒有 ... 表` 或 `資料庫的 ... 表缺欄位` | 資料庫是舊結構。更新版本時照 11.4 升級。第一次上線不應該出現（打包時已經升級好），出現的話回報 |
| `address already in use` 或「連接埠被別的程式占用」 | 8000 連接埠被別的程式占用 |
| 「沒有回應：等了 20 秒」 | 程式可能還在啟動。過一分鐘再執行一次 `sh post-restart.sh`；還是一樣就看 `server.log` 並回報 |
| 「一直沒有放開 ... server.lock.d」 | 伺服器沒有 `flock` 工具時才會出現。用 `ps -ef \| grep "[r]un.sh"` 確認沒有其他啟動在跑，再刪掉這個資料夾 |

兩個腳本的分工：

- `run.sh`：啟動伺服器本身。它會一直佔住終端機，輸出寫到 `~/mir/server.log`。
- `post-restart.sh`：在背景執行 `run.sh`，確認伺服器有回應後回報。平常用這個。
- 伺服器已經在跑的時候，再執行任何一個都不會開第二個；兩個同時啟動也只會開一個。
  `run.sh` 用 `flock`（Linux 內建的鎖定工具）做到這點；沒有 `flock` 時改用 `server.lock.d` 資料夾當鎖。
  資料夾裡的 `server.lock` 檔案不用刪。

- [ ] **使用者**：在伺服器上檢查（右邊是應該看到的數字）。數字不一樣就截圖回報。

```sh
curl -s -o /dev/null -w "%{http_code}\n" http://127.0.0.1:8000/api/health    # 200
curl -s -o /dev/null -w "%{http_code}\n" http://127.0.0.1:8000/              # 200
curl -s -o /dev/null -w "%{http_code}\n" http://127.0.0.1:8000/.env          # 404
curl -s -o /dev/null -w "%{http_code}\n" http://127.0.0.1:8000/data/mir.db   # 404
curl -s -o /dev/null -w "%{http_code}\n" http://127.0.0.1:8000/docs          # 404
curl -s -o /dev/null -w "%{http_code}\n" http://127.0.0.1:8000/api/reports   # 401
tail -n 30 ~/mir/server.log
```

#### 停止伺服器

**使用者**要停止伺服器時，一律把下面這一段**整段**貼上（第 7.1、9、11 節也用它）。
它先看 `server.pid` 記的編號是不是本系統：指令裡有 `-m mir api` 才停止它，別的程式不會被停掉。

```sh
(
pid=$(cat ~/mir/server.pid 2>/dev/null)
if [ -n "$pid" ] && kill -0 "$pid" 2>/dev/null; then
    cmd=$(tr '\0' ' ' 2>/dev/null < "/proc/$pid/cmdline") || cmd=$(ps -p "$pid" -o args=)
    case "$cmd" in
        *"-m mir api"*)
            kill "$pid"
            n=0
            while kill -0 "$pid" 2>/dev/null && [ "$n" -lt 10 ]; do sleep 1; n=$((n + 1)); done
            if kill -0 "$pid" 2>/dev/null; then echo "停止：等了 10 秒，伺服器還在跑。先回報。"; exit 1; fi
            ;;
        *"/mir/run.sh"*)
            echo "停止：伺服器正在啟動中，沒有停止任何程式。過 10 秒再貼一次。"
            exit 1
            ;;
        *)
            echo "停止：編號 $pid 不是本系統，沒有停止任何程式。它的指令是：$cmd"
            exit 1
            ;;
    esac
fi
left=$(ps -ef | grep "[m]ir api")
if [ -n "$left" ]; then
    echo "停止：還有本系統的程式在跑（不是 server.pid 記的那個）。先回報："
    echo "$left"
    exit 1
fi
rm -f ~/mir/server.pid
echo "伺服器停好了（現在沒有在跑）。"
)
```

看到「伺服器停好了」才算停好。伺服器本來就沒在跑時，也會看到這句。

如果出現「不是本系統」，通常是機器重開過，`server.pid` 是舊的，那個編號現在是別的程式。
先執行 `ps -ef | grep "[m]ir api"`；沒有任何輸出就刪掉舊檔案 `rm ~/mir/server.pid`，再貼一次上面那段。
有輸出就回報。

## 7. 開機自動啟動

`post-restart.sh` 做這些事：

1. 先問一次 `http://127.0.0.1:8000/api/health`。已經是本系統在回應，就印出「伺服器在執行」和 PID
   然後結束，**不會再開一個**。
2. 回應的是別的程式（連接埠被占用）就停下來，不啟動。
3. 沒有回應就在背景執行 `run.sh`（關掉終端機也不會停），每秒問一次，最多等約 20 秒。
4. 有回應才回報成功；失敗時印出原因和 `server.log` 最後 20 行。

要在開機時執行的指令只有一行：

```sh
sh ~/mir/post-restart.sh
```

Agent37 的做法（2026-11-29 實測）：每次開機會以 `node` 身分執行 `~/.agent37/hooks/post-restart.sh`
（最多跑 5 分鐘）。首次上線時已經建好，內容只有一行，把結果寫進 `~/mir/boot-hook.log`：

```sh
#!/bin/sh
sh "$HOME/mir/post-restart.sh" >> "$HOME/mir/boot-hook.log" 2>&1
```

- [ ] **使用者**：確認它在，而且可以執行（權限開頭是 `-rwx`）：`ls -l ~/.agent37/hooks/post-restart.sh`。
  不在就照上面的內容建立，再執行 `chmod 755 ~/.agent37/hooks/post-restart.sh`。
- 只有 `/home/node` 底下的檔案在平台更新後會保留，所以設定、資料庫、這個開機檔都放在家目錄。

`run.sh` 不會在程式當掉後自動重開。發現網頁打不開時，看 `server.log`，再執行 `post-restart.sh`。
`server.log` 會一直變長，不會自動清除。太大時，停止伺服器、把它改名、再啟動。

- [ ] **使用者**：重開機測試（設定好開機指令後做一次）：重開沙盒，不手動做任何事，
  等一下後打開公開網址。

### 7.1 連跑兩次，確認只有一個伺服器

- [ ] **使用者**：先照第 6 節「停止伺服器」貼那一段，看到「伺服器停好了」。
- [ ] **使用者**：把下面整段貼上。它啟動兩次，然後數伺服器有幾個。

  ```sh
  sh ~/mir/post-restart.sh
  cat ~/mir/server.pid
  sh ~/mir/post-restart.sh
  cat ~/mir/server.pid
  echo "伺服器數量：$(ps -ef | grep -c '[m]ir api')"
  ps -ef | grep "[m]ir api"
  ```

- [ ] **使用者**：下面三項全部符合才算通過。
  - 兩次都印出「伺服器在執行」，而且 PID 是同一個數字。
  - 兩次 `cat` 印出同一個數字。
  - 最後印出「伺服器數量：1」，下面只列出一行，那一行有 `-m mir api`。

  不符合就截圖回報。不要自己停掉任何程式。

## 8. 公開網址和 HTTPS

- [ ] **使用者**：設定公開網址。網址、HTTPS 憑證、連接埠的設定方式：部署時確認。
- [ ] **使用者**：確認下面三件事。公開網址如果現在才拿到，照第 9.1 節填進 `.env`。

一定要符合：

- 使用者只用 `https://` 網址。
- 不要在 `http://` 網址上輸入密碼。密碼會沒有加密就在網路上傳送。
- 如果 8000 連接埠本身可以從外面用 `http://` 直接連到，要在平台上關掉直接連線。做法：部署時確認。

如果輸入正確密碼後又回到登入頁，常見原因是用了 `http://` 網址。因為 `COOKIE_SECURE=true`，
瀏覽器不會在 `http://` 上送出登入 cookie。

## 9. TRUSTED_PROXIES

為什麼重要：同一個 IP（網路位址）15 分鐘內登入失敗 5 次，會鎖 15 分鐘。
如果前面有反向代理，伺服器看到的可能全是代理的 IP。
這樣一個陌生人亂猜密碼，所有人（包括 client）都會一起被鎖。

**2026-11-29 在 Agent37 實測到的代理行為**（暫停伺服器，用臨時程式印出收到的標頭）：

- 從公開網址進來的連線，伺服器看到的來源全部是 `10.90.0.1`（代理）。這個位址可能會變，以你的實測為準。
- 代理會把 `X-Real-IP` 標頭**蓋掉**，換成使用者真正的 IP：使用者自己帶一個假的，伺服器收到的還是真的。
- 代理**不設** `X-Forwarded-For`。使用者自己帶的會原樣傳進來，所以它可以被假造。
- 所以本系統只讀 `X-Real-IP`，而且只在連線來自 `TRUSTED_PROXIES` 時才讀。`X-Forwarded-For` 一律不讀。
  `X-Real-IP` 沒有、出現兩次或格式不對時，改用代理自己的 IP 計數（和留空時一樣）。

`TRUSTED_PROXIES` 留空時，所有人都算成代理的 IP：別人猜錯 5 次，client 也會被一起鎖 15 分鐘，
但密碼不會因此被猜中。下面的驗收通過後才填，沒通過就一直留空。

用到兩個 `.env` 欄位，都不是秘密，可以顯示在畫面上：

- `TRUSTED_PROXIES`：代理的 IP。程式也接受網段寫法（例如 `10.90.0.1/32`），但這一節只填一個位址（看最後的「注意」）。
- `MIR_DEBUG_LOGIN_IP`：`true` 時，每次登入失敗都會在 `server.log` 印一行「計數用的 IP」
  （不印帳號和密碼）。只在這一節驗收時開，做完改回 `false`。

**這一節全部由使用者操作。** 會用到兩個視窗：

- **伺服器視窗**：SSH 連上伺服器，`su - node` 之後的那個視窗。
- **電腦視窗**：自己 Windows 電腦上的 PowerShell。

這一節一共會送 2 次故意打錯的登入。不要多送，15 分鐘內同一個 IP 錯 5 次會被鎖。

### 9-A 查你電腦的公開 IP

- [ ] **使用者**：在**電腦視窗**執行下面兩行，把印出的 IP 都記下來，下面叫它們「我的 IP」。
  第一行是 IPv4（例如 `118.232.x.x`）；第二行在有 IPv6 的網路會印出 IPv6（有冒號的那種），
  沒有 IPv6 時會印出和第一行一樣的值。代理看到的可能是其中任何一個，兩個都算「我的 IP」。

```powershell
(Invoke-WebRequest -UseBasicParsing https://api.ipify.org).Content
(Invoke-WebRequest -UseBasicParsing https://api64.ipify.org).Content
```

### 9-B 先在 TRUSTED_PROXIES 留空的狀態下開除錯日誌

- [ ] **使用者**：在**伺服器視窗**把下面整段貼上。它把 `TRUSTED_PROXIES` 清空、
  `MIR_DEBUG_LOGIN_IP` 設成 `true`（舊的 `.env` 沒有這一行就加上），然後只印出這兩行。

```sh
cd ~/mir
grep -q '^MIR_DEBUG_LOGIN_IP=' .env || echo 'MIR_DEBUG_LOGIN_IP=false' >> .env
sed -i 's/^TRUSTED_PROXIES=.*/TRUSTED_PROXIES=/; s/^MIR_DEBUG_LOGIN_IP=.*/MIR_DEBUG_LOGIN_IP=true/' .env
grep -E '^(TRUSTED_PROXIES|MIR_DEBUG_LOGIN_IP)=' .env
```

  應該剛好看到 `TRUSTED_PROXIES=` 和 `MIR_DEBUG_LOGIN_IP=true` 兩行。

- [ ] **使用者**：照第 6 節「停止伺服器」貼那一段，看到「伺服器停好了」，再執行
  `sh ~/mir/post-restart.sh`。然後執行 `grep MIR_DEBUG_LOGIN_IP= ~/mir/server.log | tail -n 1`，
  要看到「MIR_DEBUG_LOGIN_IP=true：登入失敗時紀錄會印出計數用的 IP」。

### 9-C 帶假標頭送一次登入（TRUSTED_PROXIES 還是空的）

- [ ] **使用者**：在**電腦視窗**把下面整段貼上。第一行換成你的公開網址。
  帳號和密碼是故意亂寫的，**不要**換成真的。`203.0.113.66` 和 `198.51.100.77` 是故意假造的 IP。

```powershell
$URL = "https://xxx.agent37.example"
$fake = @{ "X-Real-IP" = "203.0.113.66"; "X-Forwarded-For" = "198.51.100.77" }
$body = '{"username":"check-only","password":"not-a-real-password"}'
try {
    Invoke-WebRequest -UseBasicParsing -Uri "$URL/api/auth/login" -Method Post -ContentType "application/json" -Headers $fake -Body $body | Out-Null
    "結果：不是 401，回報"
} catch { "結果：" + [int]$_.Exception.Response.StatusCode }
```

  要看到「結果：401」。不是 401 就停下來回報：「結果：0」是根本沒連上（網址或網路的問題）；
  「結果：403」通常是網址打錯，也可能是平台擋下了請求。

- [ ] **使用者**：在**伺服器視窗**執行：

```sh
date -u; grep 'MIR_DEBUG_LOGIN_IP 登入失敗' ~/mir/server.log | tail -n 3
```

  看**最後一行**。第一行印的是現在的時間（UTC），用來確認你看的是剛才那次，不是更早的紀錄：
  每次送出後，最後一行都要比上一次多一行新的。沒有多出來就是那次沒有被計數，停下來回報。
  會看到像這樣的一行（數字換成你的）：

```text
[api] MIR_DEBUG_LOGIN_IP 登入失敗：計數用的 IP=10.90.0.1（計數鍵=10.90.0.1，連線來源=10.90.0.1，收到的 X-Real-IP='我的 IP'，收到的 X-Forwarded-For='198.51.100.77'）
```

判讀（四項都符合才算通過）：

| 看哪裡 | 要符合 | 意思 |
| --- | --- | --- |
| `收到的 X-Real-IP=` | 剛好是「我的 IP」其中一個（IPv4 或 IPv6） | 代理把假的 `203.0.113.66` 蓋掉了。這是能不能設定的關鍵 |
| `收到的 X-Forwarded-For=` | 是 `'198.51.100.77'` | 證明這個標頭會被假造（本系統不讀它，正常） |
| `連線來源=` | `10.`、`172.16.` 到 `172.31.`、`192.168.` 開頭的內部位址 | 這是代理的 IP。記下來，下面叫它「代理 IP」 |
| `計數用的 IP=` | 和「代理 IP」一樣 | 留空時只看連線來源，假標頭沒有作用 |

- 四項都符合：做 9-D。
- 任何一項不符合：**不要**設定 `TRUSTED_PROXIES`。直接做 9-E（只關掉除錯日誌），然後把那一行回報。
  特別是 `收到的 X-Real-IP=` 出現 `203.0.113.66` 或是空的，代表代理沒有蓋掉它，
  設了反而能被人假造 IP 繞過鎖定。

### 9-D 設定 TRUSTED_PROXIES，再送一次假標頭確認

- [ ] **使用者**：在**伺服器視窗**貼下面整段。第一行換成你記下的「代理 IP」（只填這一個位址，不要填網段）。

```sh
PROXY_IP="10.90.0.1"
cd ~/mir
sed -i "s|^TRUSTED_PROXIES=.*|TRUSTED_PROXIES=$PROXY_IP|" .env
grep -E '^(TRUSTED_PROXIES|MIR_DEBUG_LOGIN_IP)=' .env
```

  應該看到 `TRUSTED_PROXIES=代理 IP` 和 `MIR_DEBUG_LOGIN_IP=true`。

- [ ] **使用者**：照第 6 節停止伺服器，看到「伺服器停好了」再執行 `sh ~/mir/post-restart.sh`。
- [ ] **使用者**：在**電腦視窗**再貼一次 9-C 的那一段 PowerShell（同一個網址），要看到「結果：401」。
- [ ] **使用者**：在**伺服器視窗**再執行一次 9-C 的 `date -u; grep ...` 那一行，看多出來的最後一行。

判讀：

| 看哪裡 | 要符合 |
| --- | --- |
| `計數用的 IP=` | 剛好是「我的 IP」其中一個。不是 `203.0.113.66`、不是 `198.51.100.77`、也不是代理 IP |
| `計數鍵=` | 和「我的 IP」一樣（IPv6 會顯示成 `/64` 網段，也算通過） |
| `連線來源=` | 還是「代理 IP」 |

- 全部符合：通過。做 9-E 關掉除錯日誌，`TRUSTED_PROXIES` 保留。
- 任何一項不符合：在**伺服器視窗**執行下面這行，把 `TRUSTED_PROXIES` 清空，再做 9-E，然後把那一行回報。

```sh
sed -i 's/^TRUSTED_PROXIES=.*/TRUSTED_PROXIES=/' ~/mir/.env && grep '^TRUSTED_PROXIES=' ~/mir/.env
```

### 9-E 關掉除錯日誌

- [ ] **使用者**：在**伺服器視窗**貼下面整段，應該看到 `MIR_DEBUG_LOGIN_IP=false`。

```sh
sed -i 's/^MIR_DEBUG_LOGIN_IP=.*/MIR_DEBUG_LOGIN_IP=false/' ~/mir/.env
grep -E '^(TRUSTED_PROXIES|MIR_DEBUG_LOGIN_IP)=' ~/mir/.env
```

- [ ] **使用者**：照第 6 節停止伺服器，再執行 `sh ~/mir/post-restart.sh`。
- [ ] **使用者**：把結果記下來：通過（`TRUSTED_PROXIES=代理 IP`）或沒通過（留空）。

注意：

- 只填代理自己的位址。不要為了省事填很大的範圍（例如 `10.0.0.0/8` 或 `0.0.0.0/0`）。
  同一個平台上的其他機器也在 `10.` 網段裡，它們可以不經過代理直接連進來、自己帶假的 `X-Real-IP`。
  只有在平台說明代理會用好幾個位址時，才改成能包含它們的**最小**網段。
- 機器重開或平台更新後，代理 IP 可能變。變了的話，伺服器會改回用代理 IP 計數（和留空一樣，不會被假造），
  只是又變成大家一起被鎖。發現 client 莫名被鎖時，重做一次 9-B 到 9-E。

### 9.1 MIR_ALLOWED_ORIGINS（首次上線填公開網址）

使用者的決定：首次上線就把 Agent37 給的公開網址填進去。

登入、登出，以及「採用」等會存檔的動作，伺服器會比對兩件事：瀏覽器說自己在哪個網址（`Origin`），
和這個請求要送到哪個主機名稱。對不上就拒絕，回應是 403 `請求來源不符`，防止別的網站借用你的登入。

主機名稱只看 `Host`。Agent37 的代理會把 `Host` 改成內部名稱（例如 `10.90.0.101:8000`），
而且不帶 `X-Forwarded-Host`。伺服器**從不讀** `X-Forwarded-Host`（就算設了 `TRUSTED_PROXIES` 也不讀），
因為那個值只可能是使用者自己帶的。
`MIR_ALLOWED_ORIGINS` 填了公開網址，就算代理改了 `Host`，
從公開網址登入和存檔也不會因為來源不符被擋。

格式：`https://` 加主機名稱，不要有路徑，結尾不要斜線，不能用 `*`
（網址有特別的連接埠才加 `:連接埠`；有多個網址才用逗號分開）：

```text
MIR_ALLOWED_ORIGINS=https://xxx.agent37.example
```

**為什麼填自己的網址沒有害處：**

- 它只多允許一個來源：**你自己的公開網址**。比對要完全一樣，同一個平台上別人的子網域不算。
- `Origin` 是瀏覽器自己填的，別的網站上的程式改不了。所以別的網站不會因為這一行而能登入或存檔。
- 密碼、登入 cookie、存檔需要的安全標頭，這些檢查都照舊。它不會讓任何人不用密碼就進來。
- （不是瀏覽器的程式可以亂填 `Origin`，但它沒有你的密碼和登入 cookie，一樣進不來。）

有害的是填錯：填別人的網址，等於信任別人。只填 Agent37 給你、和瀏覽器網址列一樣的那一個。
公開網址換了，就把舊的換掉，不要兩個都留著。

怎麼檢查（`.env` 改過之後，照第 6 節停止伺服器再啟動，才會生效）：

- [ ] **使用者**：這個值和瀏覽器網址列的 `https://` 加主機名稱逐字相同。
- [ ] **使用者**：第 5.4 節的指令印出的就是這個網址。
- [ ] **使用者**：伺服器啟動後，在伺服器執行下面整段。先把第一行換成你的公開網址。
  帳號和密碼是故意亂寫的，**不要**換成真的。

  ```sh
  MY_URL="https://xxx.agent37.example"
  try() {
      curl -s -o /dev/null -w "%{http_code}\n" -H 'Content-Type: application/json' -H "Origin: $1" \
          -d '{"username":"check-only","password":"not-a-real-password"}' http://127.0.0.1:8000/api/auth/login
  }
  echo "自己的網址：$(try "$MY_URL")"                         # 401
  echo "別人的網址：$(try "https://other.example.com")"       # 403
  ```

  - 「自己的網址：401」：來源通過了，只是帳號密碼不對。正確。
  - 「別人的網址：403」：別的來源照樣被擋。正確。
  - 其他結果就截圖回報。

  回 401 的那一次會算一次「打錯密碼」（15 分鐘內 5 次會鎖 15 分鐘），整段不要連續跑很多次。
  `server.log` 會多一行「請求來源不符」，裡面的來源是 `other.example.com`，那是這次測試造成的。

被 403 擋下時怎麼處理看第 10.2 節。

## 10. 驗收清單

用 Mac 的 Safari，打開公開的 `https://` 網址。登入用第 5.1 節建立的同一個帳號
（就是之後給 client 用的那一個）。瀏覽器問要不要儲存密碼時，選不要。

**有問題截圖回報，不要自己判斷。** 任何一項和寫的不一樣：截圖、記下網址和時間，回報。
項目裡寫明照哪一節處理的才照做。截圖不要拍到密碼和 `.env`。
Claude 聊天可以解釋某一項在檢查什麼，不能代替你打勾。

- [ ] **使用者**：看到登入頁，網址是 `https://` 開頭。
- [ ] **使用者**：還沒登入時打開「網址/reports」，會被帶到登入頁。
- [ ] **使用者**：還沒登入時打開「網址/api/reports」，只看到「請先登入」，沒有任何報告。
- [ ] **使用者**：打錯一次密碼，顯示「帳號或密碼錯誤」。（不要連續錯 5 次，會被鎖 15 分鐘。）
- [ ] **使用者**：在 Agent37 上，用 Mac Safari 打開公開的 `https://` 網址登入，沒有被 403「請求來源不符」擋下。被擋下就照第 10.2 節處理，再試一次。
- [ ] **使用者**：輸入正確密碼可以登入。
- [ ] **使用者**：報告清單看得到報告，篩選可以用。
- [ ] **使用者**：在 Mac Safari 實機打開「最近的報告」，在來源網域框打字後立刻點一個勾選框，確認畫面和網址一致、剛打的網域條件沒有消失。發生問題就截圖並記下網址回報，不要自己判斷或修改。
- [ ] **使用者**：主題的下拉選單顯示中文名稱，畫面沒有「讀不到關鍵字清單」的提示。
- [ ] **使用者**：點一篇報告，看得到摘要、數字和原文句子的表格；原文連結打得開。
- [ ] **使用者**：在報告詳細頁按重新整理，頁面一樣正常。
- [ ] **使用者**：「即時動態」頁顯示「已連線」。
- [ ] **使用者**：保持即時動態頁開著，在伺服器執行下面的指令，幾秒內畫面出現一筆 `deploy_check`。
- [ ] **使用者**：登出後回到登入頁；再打開「網址/reports」要重新登入。
- [ ] **使用者**：「網址/.env」顯示找不到（404）。
- [ ] **使用者**：「網址/data/mir.db」顯示找不到（404），沒有下載任何檔案。
- [ ] **使用者**：「網址/docs」顯示找不到（404）。
- [ ] **使用者**：第 7.1 節連跑兩次，伺服器只有一個。
- [ ] **使用者**：第 9 節 9-A 到 9-E 做完，記下結果（`TRUSTED_PROXIES` 設好了，或沒通過、留空並已回報），
  而且 `MIR_DEBUG_LOGIN_IP=false`。
- [ ] **使用者**：第 9.1 節的三項檢查通過。
- [ ] **使用者**：第 10.1 節的指令看到「採用與匯出驗收通過」。
- [ ] **使用者**：第 10.3 節睡眠測試通過，記下等了多久。
- [ ] **使用者**：第 10.3 節重開機測試通過，記下等了多久。
- [ ] **使用者**：上面全部通過後，親口把帳號和密碼告訴 client。不經過 Claude 或任何 AI，
  不寫成訊息或檔案。

即時動態測試指令（它會在伺服器的資料庫寫一筆測試紀錄）：

```sh
cd ~/mir
PYTHONPATH=src .venv/bin/python -c "from mir import db; db.log_activity('deploy_check', reason='部署驗收測試', engine=db.get_engine('sqlite:///data/mir.db'))"
```

如果顯示「已連線」但新紀錄沒有出現，或畫面一直重新連線，記下情況回報。
可能是平台的代理切斷或暫存了即時連線（部署時確認）。

### 10.1 採用與匯出（用指令測）

網頁的「挑選與歸類」頁（s21 前端）還沒做，先用指令走同一組 API。頁面做好後，改在網頁上點。

它會做這些事：登入、挑一篇**已摘要、還沒決定**的報告按「採用」、下載匯出檔並確認打得開、
把那篇改回「未決定」、登出。client 已經決定過的報告不會被動到。
這篇報告的修改歷史和動態紀錄會多出「採用」和「改回」兩筆，這是正常的。

**使用者**執行。它會問密碼，所以只在你自己直接打字的伺服器終端機執行。
如果那個終端機是由 AI 助理代打指令，或 AI 看得到你打的內容，不要在那裡打密碼，回報。

在伺服器上執行。先把整段複製到記事本，把第二行的 `URL` 換成公開網址（要 `https://` 開頭），
再整段貼上。它會問帳號和密碼；密碼輸入時畫面不顯示，也不會留在指令紀錄裡。
記事本裡只改網址，帳號和密碼不要寫進去。

```sh
(
URL="https://把這裡換成公開網址"
URL=${URL%/}
PY="$HOME/mir/.venv/bin/python"
stop() { echo "停止：$1"; exit 1; }
case "$URL" in
    *公開網址*) stop "先把 URL 換成你的公開網址。" ;;
    https://* | http://127.0.0.1:*) ;;
    *) stop "網址要用 https:// 開頭，不然密碼會沒有加密就傳出去。" ;;
esac

work=$(mktemp -d) || stop "建不了暫存資料夾。"
logged_in=""
finish() {
    stty echo 2>/dev/null
    if [ -n "$logged_in" ]; then
        curl -s -o /dev/null -b "$work/cookies" -H 'Content-Type: application/json' \
            -H 'X-MIR-Request: 1' -H "Origin: $URL" -d '{}' "$URL/api/auth/logout"
    fi
    rm -rf "$work"
}
trap finish EXIT

printf '帳號：'
IFS= read -r MIR_USER
printf '密碼（輸入時畫面不顯示）：'
stty -echo 2>/dev/null
IFS= read -r MIR_PASS
stty echo 2>/dev/null
echo

code=$(MIR_USER="$MIR_USER" MIR_PASS="$MIR_PASS" "$PY" -c 'import json, os, sys
sys.stdout.write(json.dumps({"username": os.environ["MIR_USER"], "password": os.environ["MIR_PASS"]}))' |
    curl -sS -o "$work/answer" -w '%{http_code}' -c "$work/cookies" -H 'Content-Type: application/json' \
        -H 'X-MIR-Request: 1' -H "Origin: $URL" --data-binary @- "$URL/api/auth/login")
unset MIR_PASS
[ "$code" = 204 ] || stop "登入失敗（$code）：$(cat "$work/answer" 2>/dev/null)。「請求來源不符」看 10.2 節。密碼打錯的話，連續錯 5 次會鎖 15 分鐘。"
logged_in=yes

code=$(curl -sS -o "$work/list" -w '%{http_code}' -b "$work/cookies" \
    "$URL/api/curation/reports?decision=undecided&summarized=true&page_size=1")
[ "$code" = 200 ] || stop "讀不到挑選清單（$code）。"
id=$("$PY" -c 'import json, sys
items = json.load(open(sys.argv[1], encoding="utf-8"))["items"]
sys.stdout.write(str(items[0]["id"]) if items else "")' "$work/list")
[ -n "$id" ] || stop "沒有「已摘要、還沒決定」的報告可以拿來測。什麼都沒有改。"

decide() {
    curl -sS -o "$work/answer" -w '%{http_code}' -b "$work/cookies" -X PUT -H 'Content-Type: application/json' \
        -H 'X-MIR-Request: 1' -H "Origin: $URL" -d "{\"decision\": \"$1\"}" "$URL/api/reports/$id/decision"
}

code=$(decide adopted)
[ "$code" = 200 ] ||
    stop "採用失敗（$code）：$(cat "$work/answer")。訊息是「請求來源不符」的話看 10.2 節。"
echo "1. 採用報告 #$id：200"

export_code=$(curl -sS -o "$work/export.zip" -w '%{http_code}' -b "$work/cookies" "$URL/api/curation/export")
files=""
if [ "$export_code" = 200 ]; then
    files=$("$PY" -c 'import sys, zipfile
archive = zipfile.ZipFile(sys.argv[1])
assert archive.testzip() is None
sys.stdout.write(str(len(archive.namelist())))' "$work/export.zip")
fi

code=$(decide undecided)
[ "$code" = 200 ] || stop "報告 #$id 改不回「未決定」（$code），它現在還是「採用」。回報。"
[ -n "$files" ] || stop "匯出失敗（$export_code）。報告 #$id 已經改回「未決定」。回報。"
echo "2. 下載匯出檔：zip 打得開，裡面有 $files 個檔案"
echo "3. 報告 #$id 改回「未決定」：200"
echo "採用與匯出驗收通過。"
)
```

匯出檔只放在暫存資料夾，跑完就刪掉。

### 10.2 登入或存檔被 403「請求來源不符」擋下

下面每一步都是**使用者**做。要問 Claude 聊天時，只貼伺服器紀錄的那幾行，貼之前看過一次。

1. 看伺服器紀錄。在伺服器執行：

   ```sh
   tail -n 200 ~/mir/server.log | grep -E "請求來源不符| 403" | tail -n 20
   ```

   會看到兩種行：
   - 有「請求來源不符」的行，最後面像這樣：`（Origin='...'，比對的主機='...'）`。
     `Origin=` 是瀏覽器說自己在的網址。`比對的主機=` 是伺服器拿來比對的主機名稱。
     它是內部名稱（例如 `127.0.0.1:8000`）而不是你的公開網址時，代表代理改了 `Host`。
   - 結尾是 `403 Forbidden` 的行：開頭的 IP 位址是連到伺服器的那一端，有代理時就是代理的位址。

   這樣被擋下的登入不算打錯密碼，不會讓你被鎖定。

2. 確認 `Origin=` 和你瀏覽器網址列的 `https://` 加主機名稱**完全一樣**。
   不一樣就不要把它加進任何設定，把那幾行回報（可能是別的網站送來的請求）。

3. 檢查 `~/mir/.env` 的 `MIR_ALLOWED_ORIGINS`。執行第 5.4 節的指令，印出的網址要和 `Origin=`
   一樣。沒填或打錯就改成下面的樣子（換成你的公開網址，格式看第 9.1 節），照第 5 步重新啟動，
   再登入一次：

   ```text
   MIR_ALLOWED_ORIGINS=https://xxx.agent37.example
   ```

4. `TRUSTED_PROXIES` 不用為了這個問題改：伺服器不讀 `X-Forwarded-Host`，Agent37 的代理也不帶它
   （2026-11-29 實測），所以來源比對只靠 `Host` 和 `MIR_ALLOWED_ORIGINS`。`TRUSTED_PROXIES` 只照第 9 節 9-A 到 9-E 的驗收結果設定，不要猜。

5. 重新啟動的做法：照第 6 節「停止伺服器」貼那一段，看到「伺服器停好了」再執行
   `sh ~/mir/post-restart.sh`。`.env` 只在啟動時讀取，沒有重新啟動就不會生效。
   啟動失敗時看畫面上的訊息（例如來源寫錯格式）。

6. 用公開網址再登入一次，然後重跑第 10.1 節的指令。還是被擋就把第 1 步的那幾行回報。
   `server.log` 不會記密碼和登入 cookie；貼出來之前還是自己看過一次。

### 10.3 睡眠與重開機測試（使用者操作）

Agent37 的執行個體閒置一段時間會睡著（2026-11-29 平台設定：閒置 900 秒，也就是 15 分鐘）。
這一節確認兩件事：睡著後有人打開網址，服務會自己回來；重開機後，開機檔（第 7 節）有跑。
兩次都要記下等了多久。

準備一張表，每次填一列：

| 測試 | 開始的時間 | 第一次看到登入頁的時間 | 等了多久 | 伺服器有沒有重新啟動（看下面的檢查） |
| --- | --- | --- | --- | --- |
| 睡眠 | | | | |
| 重開機 | | | | |

**檢查指令**（兩個測試都用）：SSH 連上伺服器、`su - node` 之後，把下面整段貼上。

```sh
uptime
echo "伺服器啟動紀錄（最後 3 次）："; grep "==== " ~/mir/server.log | tail -n 3
echo "開機檔紀錄（最後 3 行）："; tail -n 3 ~/mir/boot-hook.log
echo "伺服器數量：$(ps -ef | grep -c '[m]ir api')"
```

怎麼看：

- `uptime` 的 `up 3 min` 是機器開了多久。很短代表剛開機。
- 「伺服器啟動紀錄」每次啟動一行，`====` 後面是啟動時間（UTC，台灣時間要加 8 小時）。
- 「開機檔紀錄」最後一行是「伺服器在執行……有回應」代表開機檔有跑而且成功。
- 「伺服器數量」一定要是 1。

#### 睡眠測試

- [ ] **使用者**：讓執行個體睡著。在 Agent37 平台上有讓它睡眠（sleep 或 stop）的按鈕就按（名稱部署時確認）。
  找不到按鈕就讓它閒置：關掉所有開著這個網址的分頁和 SSH 視窗，等 20 分鐘。
- [ ] **使用者**：在平台上確認狀態變成睡眠（或停止）。確認不了也繼續，但在表上註明「沒確認有睡著」。
- [ ] **使用者**：記下時間，用瀏覽器打開公開網址。一直沒出來就每 30 秒重新整理一次，最多等 5 分鐘。
  看到登入頁就記下時間。
- [ ] **使用者**：登入一次，確認報告清單看得到。
- [ ] **使用者**：貼上面的檢查指令。

判讀：

- 登入頁出現、可以登入、「伺服器數量：1」：通過。
  - 「伺服器啟動紀錄」最後一行的時間在睡眠之後：睡醒等於重開機，開機檔讓伺服器重新啟動了。
  - 沒有新的一行：睡眠只是暫停，伺服器一直都在。兩種都算通過，把是哪一種寫在表上。
- 等了 5 分鐘還是打不開：SSH 連上去，執行 `sh ~/mir/post-restart.sh`，記下它印的訊息，
  再貼檢查指令，全部回報。

#### 重開機測試

- [ ] **使用者**：記下時間，在 Agent37 平台上按重新啟動（restart）。
- [ ] **使用者**：每 30 秒重新整理一次公開網址，最多等 5 分鐘。看到登入頁就記下時間。
- [ ] **使用者**：貼上面的檢查指令。

判讀（全部符合才算通過）：

- `uptime` 顯示剛開機（幾分鐘內）。
- 「伺服器啟動紀錄」最後一行的時間在你按重新啟動之後。
- 「開機檔紀錄」最後一行是「伺服器在執行……有回應」。
- 「伺服器數量：1」。

不符合：不要自己重跑或停掉任何程式，把檢查指令的輸出和表一起回報。
（2026-11-29 實測：重開機後約 10 秒網址就恢復。）

## 11. 更新版本

這一節不是首次上線的步驟。裡面每一步（包含退回上一版）都是**使用者**做；
Claude 聊天只解釋和回答問題，不看秘密。

原則（使用者 2026-11-28 決定）：

- **更新只換程式，伺服器上的資料庫一定要保留。** 伺服器資料庫裡有 client 在網頁上做的事和伺服器自己的紀錄。
- 打包檔裡的 `data/mir.db` **只給第一次上線用**。更新時絕對不能用它蓋掉伺服器的資料庫。
- 所以更新一律用 `-CodeOnly` 打包。`mir-update.tar.gz` 裡面沒有任何資料庫，解壓時蓋不到。
- 電腦上新蒐集的資料怎麼送到伺服器：**s23 決定**。這份文件不處理。

### 11.1 在電腦上打包並上傳

```powershell
powershell -ExecutionPolicy Bypass -File scripts\make_deploy_bundle.ps1 -CodeOnly -KeywordsPath "data\MIR_報告關鍵字清單_v1.xlsx"
```

把 `dist\mir-update.tar.gz` 上傳到伺服器家目錄。然後在伺服器確認它沒有資料庫：

```sh
tar -tzf ~/mir-update.tar.gz | grep -x "data/mir.db"      # 不能有任何輸出
```

如果印出 `data/mir.db`，代表拿錯檔案了，停下來，不要解壓。

### 11.2 停止伺服器，先備份伺服器的資料庫

先照第 6 節「停止伺服器」貼那一段。看到「伺服器停好了」，再備份：

```sh
mkdir -p ~/mir-db-backups
cd ~/mir
.venv/bin/python scripts/bundle_tools.py copy-db data/mir.db ~/mir-db-backups/mir-$(date +%Y%m%d-%H%M%S).db
ls -l ~/mir-db-backups/
cd ~
```

一定要看到「資料庫複製完成，integrity_check = ok」才能繼續。失敗就停下來回報。
備份不會自動清除。

### 11.3 換上新程式，把伺服器的設定和資料庫放回去

把下面這一段**整段**貼到伺服器的終端機（包含最前面的 `(` 和最後面的 `)`，不要一行一行貼）。
它先做檢查，全部通過才搬資料夾；任何一項不通過就印出「停止」，什麼都不搬。

```sh
(
set -eu
stop() { echo "停止：$1 什麼都沒有搬動。"; exit 1; }

# 現在的 ~/mir 要是完整的安裝。上次更新做到一半（包含套件沒裝完）時，這裡會停下來，
# 真正的資料庫和完整的舊版不會被搬走。
for f in mir/data/mir.db mir/.env mir/.venv/bin/python mir/.venv/mir-installed; do
    [ -f "$HOME/$f" ] || stop "找不到 ~/$f（上次更新可能做到一半，看下面「更新做到一半」）。"
done
if [ -f ~/mir/server.pid ] && kill -0 "$(cat ~/mir/server.pid)" 2>/dev/null; then
    stop "~/mir/server.pid 記的程式還在執行，先照 11.2 停止伺服器。"
fi
[ -f ~/mir-update.tar.gz ] || stop "找不到 ~/mir-update.tar.gz。"
names=$(tar -tzf ~/mir-update.tar.gz) || stop "~/mir-update.tar.gz 打不開（可能沒有上傳完整）。"
if echo "$names" | grep -qxE '(\./)?data/mir\.db'; then
    stop "這個打包檔裡有資料庫，拿錯檔案了。"
fi

# 上次更新留下的 ~/mir-old 先改名。
if [ -d ~/mir-old ]; then mv ~/mir-old ~/mir-old-$(date +%Y%m%d-%H%M%S); fi
mv ~/mir ~/mir-old
mkdir ~/mir
tar -xzf ~/mir-update.tar.gz -C ~/mir
mkdir -p ~/mir/data

cp -p ~/mir-old/.env ~/mir/.env
cp -p ~/mir-old/data/mir.db* ~/mir/data/
if [ -f ~/mir-old/data/auth.db ]; then cp -p ~/mir-old/data/auth.db* ~/mir/data/; fi
ls -l ~/mir/data/
echo "換好了。接著做 11.4。"
)
```

最後要看到「換好了」。`ls` 要列出 `mir.db`、`topic_names.json`，登入過的話還有 `auth.db`。

`mir.db*` 的星號會一起複製 `mir.db-wal`、`mir.db-shm`、`mir.db-journal`（有的話）。
這些輔助檔一定要和同一份 `mir.db` 放在一起，而且要在伺服器停止時複製。

如果新版本的 `.env.server.example` 比你的 `.env` 多了欄位，把新欄位補進 `~/mir/.env`。

#### 更新做到一半

情況：上面那段開始搬資料夾了，但沒有看到「換好了」（例如磁碟滿了、連線斷了），
或 11.4 的套件沒有裝完。這時舊版和原本的資料庫在 `~/mir-old/`。**不要**刪任何資料夾。
先照第 6 節「停止伺服器」貼那一段，再把下面整段貼上，它會把舊版放回 `~/mir`：

```sh
(
set -eu
stop() { echo "停止：$1 什麼都沒有搬動。"; exit 1; }

if [ -f ~/mir/server.pid ] && kill -0 "$(cat ~/mir/server.pid)" 2>/dev/null; then
    stop "~/mir/server.pid 記的程式還在執行，先照第 6 節停止伺服器。"
fi
[ -f ~/mir-old/data/mir.db ] && [ -f ~/mir-old/.venv/bin/python ] && [ -f ~/mir-old/.venv/mir-installed ] ||
    stop "~/mir-old 不是完整的舊版（要有資料庫和裝完套件的虛擬環境）。先回報。"
if [ -f ~/mir/data/mir.db ] && [ -f ~/mir/.venv/mir-installed ]; then
    stop "~/mir 是完整的安裝，不是做到一半的狀態。要退回上一版請看 11.5。"
fi
if [ -e ~/mir ]; then mv ~/mir ~/mir-half-$(date +%Y%m%d-%H%M%S); fi
mv ~/mir-old ~/mir
echo "舊版放回 ~/mir 了。解決原因後，從 11.2 重新做。"
)
```

### 11.4 安裝套件、升級資料庫、啟動

把下面這一段**整段**貼上。它照順序做三件事：安裝套件、把伺服器的資料庫升級到新版需要的結構、啟動。
前一步失敗就停下來，不會做下一步。

```sh
(
set -eu
stop() { echo "停止：$1"; exit 1; }
cd ~/mir
PY=$(uv python find 3.14) || stop "找不到 Python 3.14（第 4 節）。什麼都沒有改，伺服器沒有啟動。回報。"
"$PY" -m venv .venv
rm -f .venv/mir-installed
.venv/bin/python -m pip install -r requirements.txt ||
    stop "套件沒有裝完，資料庫沒有動，伺服器沒有啟動。看上面的 ERROR；解決不了就照 11.5 退回上一版並回報。"
touch .venv/mir-installed
PYTHONPATH=src .venv/bin/python -m mir.api migrate ||
    stop "資料庫沒有升級成功，伺服器沒有啟動。看上面的訊息；照下面的說明處理，或照 11.5 退回上一版並回報。"
sh post-restart.sh
)
```

升級指令（`python -m mir.api migrate`）的訊息。第一行「資料庫：」後面要是你的 `~/mir/data/mir.db`
（會寫成完整路徑），不是的話停下來回報。

| 訊息 | 意思和做法 |
| --- | --- |
| `資料庫已經是最新，不需要升級（沒有備份、沒有改任何東西）。` | 正常。這次的新版不用改資料庫 |
| `升級前的備份：...`、`已新增：...`、`完成。` | 正常。備份檔 `mir.before-migrate-日期.db` 在 `~/mir/data/`，不要刪 |
| `沒有升級：...` | 它拒絕升級（例如找不到資料庫），什麼都沒有改。照 11.5 退回上一版並回報 |
| `升級失敗：...` 和「資料庫沒有被改」 | 升級只會全部成功或全部取消，所以資料庫和升級前一樣。訊息有 `database is locked` 時，代表有程式還開著資料庫：照第 6 節停止伺服器，再貼一次 11.4。其他情況照 11.5 退回上一版並回報 |

升級只會改 `~/mir/data/mir.db`，它是 11.3 複製過來的一份。`~/mir-old/data/mir.db` 沒有被升級，
所以照 11.5 退回時，舊版用的是原本沒改過的資料庫。

**不要**用打包檔的資料庫蓋掉伺服器的資料庫來解決升級問題。

啟動後，照第 10 節再驗收一次。新版本確認沒問題之後，舊資料夾可以留著當備份。

### 11.5 退回上一版

新版本有問題時，先照第 6 節「停止伺服器」貼那一段。新版本沒啟動成功也要貼，看到「伺服器停好了」再繼續。

再把下面整段貼上。伺服器還在跑，或 `~/mir-old` 沒有完整的舊版時（例如已經退回過一次），
它會停下來，不搬任何東西。

```sh
(
set -eu
stop() { echo "停止：$1 什麼都沒有搬動。"; exit 1; }

if [ -f ~/mir/server.pid ] && kill -0 "$(cat ~/mir/server.pid)" 2>/dev/null; then
    stop "~/mir/server.pid 記的程式還在執行，先照第 6 節停止伺服器。"
fi
[ -f ~/mir-old/data/mir.db ] && [ -f ~/mir-old/.venv/bin/python ] && [ -f ~/mir-old/.venv/mir-installed ] ||
    stop "~/mir-old 沒有完整的舊版（要有資料庫和裝完套件的虛擬環境）。不要再搬任何資料夾，先回報。"
if [ -d ~/mir-bad ]; then mv ~/mir-bad ~/mir-bad-$(date +%Y%m%d-%H%M%S); fi
if [ -e ~/mir ]; then mv ~/mir ~/mir-bad; fi
mv ~/mir-old ~/mir
echo "退回上一版了。"
)
```

這次更新之後換過密碼的話，退回後舊密碼會回來（原因看 12.4）。這時**先不要**用下面的指令啟動，
改照第 12.2 節再換一次三行（伺服器還沒開，第一項跳過），它最後會啟動。然後照 12.3 檢查
（舊視窗那一項跳過）。

看到「退回上一版了」之後啟動：

```sh
sh ~/mir/post-restart.sh
```

舊資料夾改回 `~/mir` 這個名字後，它裡面的虛擬環境就可以直接用，不用重裝。
退回後用的資料庫，是更新那一刻的伺服器資料庫。新版本執行期間寫入的資料留在 `~/mir-bad/data/`，
更新前的備份在 `~/mir-db-backups/`。這些都不要刪。

## 12. 換密碼

這一節每一步都是**使用者**做。Claude 聊天只解釋，不看密碼、`.env` 和那三行。
明文密碼的規則和第 5.1 節一樣：只有使用者看得到，不經過 Claude 或任何 AI，
不寫進任何檔案、紀錄、log 或 commit。

### 12.1 要換哪幾行：三行一起換

| 做法 | 原本已經登入的瀏覽器 | 舊密碼 |
| --- | --- | --- |
| **三行一起換（用這個）** | 全部被登出，要用新密碼重新登入 | 不能用 |
| 只換 `MIR_ADMIN_PASSWORD_HASH`，pepper 不動（不要用） | **還是登入著**，直到閒置超過 12 小時，或從登入起滿 7 天 | 不能用 |

原因：登入狀態存在 `auth.db`，伺服器用 pepper 對照它，不會回頭看密碼。pepper 換掉，
舊的登入全部對不上。只換雜湊的話，擋不住已經登入的人；怕密碼被別人知道時，這樣沒有用。
`hash-password` 每次都會印出一個新的 pepper，所以三行整個換掉就好。

### 12.2 步驟

伺服器重新啟動之前，舊密碼還能用。

- [ ] **使用者**：換之前，用公開網址在一個瀏覽器視窗保持登入，等一下用它確認舊的登入被登出。
- [ ] **使用者**：在**自己的電腦**，照第 5.1 節的指令執行 `hash-password`（自己開 PowerShell，
  不要在任何 AI 工具裡跑）。輸入同一個帳號名稱和**新**密碼（至少 12 個字元，和舊的不同）。
- [ ] **使用者**：在伺服器執行 `nano ~/mir/.env`，用新的三行取代舊的三行。單引號要保留，
  其他行不動。不要另外複製一份舊的 `.env`。貼完就關掉電腦上那個 PowerShell 視窗。
- [ ] **使用者**：執行第 5.4 節的指令。沒有出現 `ApiConfigError` 才繼續。
- [ ] **使用者**：照第 6 節「停止伺服器」貼那一段，看到「伺服器停好了」。
- [ ] **使用者**：啟動，看到「伺服器在執行」。

  ```sh
  sh ~/mir/post-restart.sh
  ```

### 12.3 檢查：新密碼可以用，舊密碼不能用

用公開的 `https://` 網址在瀏覽器檢查。密碼只打在登入頁上。

- [ ] **使用者**：剛才保持登入的視窗按重新整理，**回到登入頁**。
- [ ] **使用者**：用**舊**密碼登入**一次**，顯示「帳號或密碼錯誤」。只試一次，它算一次打錯密碼。
- [ ] **使用者**：用**新**密碼登入，看得到報告清單。瀏覽器問要不要儲存密碼時，選不要。
- [ ] **使用者**：三項都通過後，要讓 client 用新密碼時，親口告訴他（規則和第 10 節最後一項一樣）。

不符合時：

- 舊密碼還能登入：確認 12.2 的改 `.env` 和重新啟動都做了。沒做就補做，再檢查一次。
- 舊密碼不能用、新密碼可以，但舊視窗沒有被登出：pepper 那一行沒有換到。重做 12.2，三行一起換。
- 新密碼登不進去：看三行是不是都換了、單引號有沒有保留。不要一直亂試：15 分鐘內錯 5 次會鎖
  15 分鐘。畫面出現「登入失敗太多次」時等時間到再試；鎖定中的結果不能當作檢查結果。
- 做完上面還是不對：截圖回報（不要拍到密碼和 `.env`），不要自己判斷。

### 12.4 退回上一版會讓舊密碼回來

更新版本時留下的舊資料夾（`~/mir-old`），裡面的 `.env` 還是那時候的三行。
如果在那次更新**之後**換過密碼，又照第 11.5 節退回上一版，伺服器用的是舊的 `.env`：
舊密碼又能用，那時候還沒過期的舊登入也可能恢復。**這種情況退回時，啟動前要照 12.2 再換一次密碼。**

## 13. 以後如果要在伺服器上跑蒐集流程

目前伺服器只顯示資料，不蒐集；唯一會呼叫 AI 的是報告頁的英文版（第 14 節）。
以後如果要在伺服器上執行 `python -m mir run`，要先處理：

- `.env` 加上 `DATABASE_URL=sqlite:///data/mir.db`。
  不加的話，蒐集流程用的是預設的 `~/mir/mir.db`，儀表板讀的是 `data/mir.db`，兩邊對不起來。
  指令要在 `~/mir` 資料夾裡執行。
- 那時才需要放搜尋的 API key（AI 的 key 見第 14 節）。
- 蒐集流程需要完整的關鍵字清單 Excel，但目前的決定是 Excel 不上伺服器。要在伺服器上蒐集，
  得先重新決定這一點。資料怎麼到伺服器：**s23 決定**。

## 14. 英文版摘要的 AI key（2026-11-30 加入）

報告詳細頁按「English」時，伺服器會呼叫 Claude（Sonnet）從原文寫英文版，所以伺服器的 `.env` 要有一行
`ANTHROPIC_API_KEY=`。沒有這行時，網站其他功能照常，只有按「產生英文版」會顯示「伺服器沒有設定 AI 的 API key」。

這一節每一步都是**使用者**做。key 是秘密：不貼進聊天、不寫進任何檔案或 commit。

### 14.1 在 Anthropic 開一把伺服器專用的 key

1. 在 Anthropic Console 另開一個 workspace（例如 `mir-server`），設每月花費上限（建議 US$10）。
2. 在這個 workspace 建立 API key。不要用自己電腦 `.env` 裡那把。
3. 程式本身另有上限：所有英文版合計每 24 小時最多 US$1（`config/summarize.toml` 的 `[english]`）。
   workspace 的月上限是備用保護。

### 14.2 把 key 放上伺服器

在自己的 PowerShell、專案根目錄執行（伺服器要醒著；睡著的話先打開網站等它醒）：

```powershell
.\.venv\Scripts\python.exe scripts\set_server_ai_key.py
```

- 出現「貼上伺服器專用的 Anthropic API key」時貼上 key，按 Enter。畫面不會顯示 key。
- 應該看到：`已寫入 ANTHROPIC_API_KEY（內容不顯示；取代舊的 0 行），.env 權限 600`，最後是 `完成。`
- 格式不對時會說「沒有送出任何東西」。

### 14.3 讓伺服器讀到新的 key

第一次放 key：不用重新啟動，下一次按「產生英文版」就會讀到。
**換** key 時：要重新啟動伺服器程式，舊的 key 才會換掉。在伺服器終端機（node 使用者）先貼第 6 節「停止伺服器」那一段，
看到「伺服器停好了」後再執行 `cd ~/mir && sh post-restart.sh`，看到「伺服器在執行」就好了。

### 14.4 拿掉 key

```powershell
.\.venv\Scripts\python.exe scripts\set_server_ai_key.py --remove
```

然後照 14.3「換 key 時」的方法重新啟動伺服器程式。之後也要到 Anthropic Console 把那把 key 停用。

### 14.5 更新版本時

第 11 節會把舊的 `.env` 整個搬回新版本，key 會留著，不用重放。
