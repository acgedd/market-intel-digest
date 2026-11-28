# 部署到 Agent37 的步驟

這份文件從「在自己電腦打包」一直寫到「在伺服器驗收」。

幾個名詞：

- 打包檔（bundle）：一個壓縮檔 `mir-bundle.tar.gz`，伺服器需要的東西都在裡面。
- 虛擬環境：Python 專用的套件資料夾（`.venv`），不影響伺服器上的其他程式。
- HTTPS：加密的網址（`https://` 開頭）。登入密碼只能走 HTTPS。
- 反向代理：擋在伺服器前面、代收網路連線再轉進來的程式。雲端平台常常有。

標「部署時確認」的地方，是 Agent37 的做法目前不知道。到時候看平台說明，不要用猜的。

標「s23 決定」的地方，到 s23 才決定，這份文件先不處理。

## 0. 部署時要先確認的事

建立伺服器前後，把下面的答案記下來：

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

怎麼建立：部署時確認。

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

```sh
cd ~/mir
python3 -m venv .venv
rm -f .venv/mir-installed
.venv/bin/python -m pip install -r requirements.txt && touch .venv/mir-installed && echo "套件安裝完成"
```

安裝要幾分鐘。看到最後一行「套件安裝完成」才繼續；有 `ERROR` 時不會出現這行。

`.venv/mir-installed` 是一個空檔案，意思是「套件裝完了」。更新和退回時（第 11 節）靠它分辨
裝到一半的版本，所以安裝套件請用上面整段指令，不要只打 `pip install`，也不要自己建這個檔案。

如果第二行出現 `ensurepip is not available`，代表伺服器缺少建立虛擬環境的系統套件。
怎麼安裝：部署時確認。

## 5. 填寫 .env

`.env` 是設定檔，裡面有登入資料。不要傳給別人，不要貼到聊天室。

```sh
cd ~/mir
cp .env.server.example .env
chmod 600 .env                   # 只有自己的帳號讀得到
```

### 5.1 產生登入帳號、密碼雜湊和 pepper

密碼雜湊是把密碼算成一串無法還原的字。pepper 是一串隨機字，用來保護登入狀態。

做法一（建議）：直接在伺服器上產生。

```sh
cd ~/mir
PYTHONPATH=src .venv/bin/python -m mir.api hash-password
```

做法二：在自己的電腦產生（專案根目錄的 PowerShell）：

```powershell
$env:PYTHONPATH="src"
.\.venv\Scripts\python.exe -m mir.api hash-password
```

照畫面輸入帳號和密碼（至少 12 個字元，輸入時畫面不會顯示）。
伺服器請用新的密碼，不要和其他地方相同。它會印出三行：

```text
MIR_ADMIN_USERNAME=...
MIR_ADMIN_PASSWORD_HASH=...
MIR_SESSION_PEPPER=...
```

這個指令只把三行印在畫面上，不會改任何檔案。電腦上原本的 `.env` 不用動。

### 5.2 編輯 .env

```sh
nano .env
```

沒有 `nano` 就用平台提供的檔案編輯器。要改的地方只有一個：
用剛剛印出的三行，取代檔案裡同名的三行。單引號要保留。

其他保持原樣：

- 四個路徑已經填好。裡面的 `~` 是「執行伺服器的那個帳號」的家目錄，帳號叫什麼都適用。
  只要照第 3 節解壓到 `~/mir` 就不用改；解壓到別的地方才要改。
  - `MIR_DB_PATH=~/mir/data/mir.db`：報告資料庫。
  - `MIR_AUTH_DB_PATH=~/mir/data/auth.db`：登入資料庫，伺服器會自己建立。
  - `MIR_WEB_DIST=~/mir/web/dist`：網頁。資料夾裡沒有 `index.html` 時，伺服器不會啟動。
  - `MIR_TOPIC_NAMES=~/mir/data/topic_names.json`：網頁上的主題中文名稱。
- 開機指令（第 7 節）要用同一個帳號執行，否則 `~` 會指到別的資料夾。
- `MIR_ALLOWED_ORIGINS=`：留空。只有第 10.2 節的情況才填。
- `COOKIE_SECURE=true`：登入 cookie 只走 HTTPS。伺服器上不要改成 false。
- `DOCS_ENABLED=false`：關掉 API 說明頁。
- `TRUSTED_PROXIES=`：先留空，第 9 節再決定。

伺服器的 `.env` **不需要**放 Claude 或 Tavily 的 API key。儀表板不呼叫 AI，也不做搜尋。

## 6. 啟動並在伺服器上檢查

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

在伺服器上檢查（右邊是應該看到的數字）：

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

要停止伺服器時，一律把下面這一段**整段**貼上（第 9、11 節也用它）。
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

要在開機時執行的指令只有一行：

```sh
sh ~/mir/post-restart.sh
```

怎麼讓 Agent37 開機時執行它：部署時確認。

在設定好之前，每次伺服器重開都要手動執行一次。
`run.sh` 不會在程式當掉後自動重開。發現網頁打不開時，看 `server.log`，再執行 `post-restart.sh`。
`server.log` 會一直變長，不會自動清除。太大時，停止伺服器、把它改名、再啟動。

重開機測試（設定好開機指令後做一次）：重開沙盒，不手動做任何事，等一下後打開公開網址。

## 8. 公開網址和 HTTPS

網址、HTTPS 憑證、連接埠的設定方式：部署時確認。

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

怎麼確認：

1. 用公開網址登入一次。
2. 打開「即時動態」頁，找步驟是 `auth` 的那一筆，看它的來源欄位。
   也可以看 `tail -n 30 ~/mir/server.log` 裡的連線位址。
3. 把它和你電腦的公開 IP 比較（在搜尋引擎查「我的 IP」）。

結果：

- 一樣：不用設定，`TRUSTED_PROXIES` 留空。
- 不一樣，而且看起來是內部位址（例如 `10.`、`172.16.` 到 `172.31.`、`192.168.`、`127.` 開頭）
  或平台的位址：那是代理。向平台確認代理的 IP 或網段，以及它會不會帶
  `X-Forwarded-For`（記錄原始來源 IP 的欄位）。確認後填進 `TRUSTED_PROXIES`。部署時確認。

填寫時只填代理自己的位址或網段，不要為了省事填很大的範圍（例如 `0.0.0.0/0`）。
填太大的話，別人可以假造來源 IP，登入鎖定就沒有用了。

改完 `.env` 要重新啟動：先照第 6 節「停止伺服器」貼那一段，看到「伺服器停好了」再執行：

```sh
sh ~/mir/post-restart.sh
```

再登入一次，確認來源欄位變成你電腦的公開 IP。

### 9.1 MIR_ALLOWED_ORIGINS（通常留空）

登入、登出，以及「採用」等會存檔的動作，伺服器會比對兩件事：瀏覽器說自己在哪個網址（`Origin`），
和這個請求要送到哪個主機名稱。對不上就拒絕，回應是 403 `請求來源不符`，防止別的網站借用你的登入。

主機名稱看 `Host`。有些代理會把 `Host` 改成內部名稱，另外用 `X-Forwarded-Host` 帶原本的名稱。
伺服器只相信 `TRUSTED_PROXIES` 裡的代理帶來的 `X-Forwarded-Host`，所以先把第 9 節設定好。

`MIR_ALLOWED_ORIGINS` 通常留空。只有登入或存檔被 403 `請求來源不符` 擋下，而且原因是平台的代理
改掉了 `Host`、又沒有從信任的代理帶 `X-Forwarded-Host` 時，才填。寫完整的來源，多個用逗號分開：

```text
MIR_ALLOWED_ORIGINS=https://xxx.agent37.example
```

也就是 `https://` 加主機名稱（網址有特別的連接埠才加 `:連接埠`）。不能有路徑，不能用 `*`。
怎麼判斷和處理看第 10.2 節。

## 10. 驗收清單

用 Mac 的 Safari，打開公開的 `https://` 網址。

- [ ] 看到登入頁，網址是 `https://` 開頭。
- [ ] 還沒登入時打開「網址/reports」，會被帶到登入頁。
- [ ] 還沒登入時打開「網址/api/reports」，只看到「請先登入」，沒有任何報告。
- [ ] 打錯一次密碼，顯示「帳號或密碼錯誤」。（不要連續錯 5 次，會被鎖 15 分鐘。）
- [ ] 在 Agent37 上，用 Mac Safari 打開公開的 `https://` 網址登入，沒有被 403「請求來源不符」擋下。被擋下就照第 10.2 節處理，再試一次。
- [ ] 輸入正確密碼可以登入。
- [ ] 報告清單看得到報告，篩選可以用。
- [ ] 在 Mac Safari 實機打開「最近的報告」，在來源網域框打字後立刻點一個勾選框，確認畫面和網址一致、剛打的網域條件沒有消失。發生問題就截圖並記下網址回報，不要自己判斷或修改。
- [ ] 主題的下拉選單顯示中文名稱，畫面沒有「讀不到關鍵字清單」的提示。
- [ ] 點一篇報告，看得到摘要、數字和原文句子的表格；原文連結打得開。
- [ ] 在報告詳細頁按重新整理，頁面一樣正常。
- [ ] 「即時動態」頁顯示「已連線」。
- [ ] 保持即時動態頁開著，在伺服器執行下面的指令，幾秒內畫面出現一筆 `deploy_check`。
- [ ] 登出後回到登入頁；再打開「網址/reports」要重新登入。
- [ ] 「網址/.env」顯示找不到（404）。
- [ ] 「網址/data/mir.db」顯示找不到（404），沒有下載任何檔案。
- [ ] 「網址/docs」顯示找不到（404）。
- [ ] 第 9 節的來源 IP 已經確認。
- [ ] 第 10.1 節的指令看到「採用與匯出驗收通過」。
- [ ] 重開沙盒後網頁自己恢復（第 7 節）。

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

在伺服器上執行。先把整段複製到記事本，把第二行的 `URL` 換成公開網址（要 `https://` 開頭），
再整段貼上。它會問帳號和密碼；密碼輸入時畫面不顯示，也不會留在指令紀錄裡。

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

3. 先設定 `TRUSTED_PROXIES`。向平台確認代理的 IP 或網段（上面那個位址是線索，怎麼填看第 9 節），
   以及代理會不會帶 `X-Forwarded-Host`。把代理填進 `~/mir/.env` 的 `TRUSTED_PROXIES`，
   照第 5 步重新啟動，再登入一次。

4. 還是被擋，或平台說代理改了 `Host`、又不帶 `X-Forwarded-Host`，就在 `~/mir/.env` 加上你自己的
   公開網址（格式看第 9.1 節），照第 5 步重新啟動：

   ```text
   MIR_ALLOWED_ORIGINS=https://xxx.agent37.example
   ```

5. 重新啟動的做法：照第 6 節「停止伺服器」貼那一段，看到「伺服器停好了」再執行
   `sh ~/mir/post-restart.sh`。`.env` 只在啟動時讀取，沒有重新啟動就不會生效。
   啟動失敗時看畫面上的訊息（例如來源寫錯格式）。

6. 用公開網址再登入一次，然後重跑第 10.1 節的指令。還是被擋就把第 1 步的那幾行回報。
   `server.log` 不會記密碼和登入 cookie；貼出來之前還是自己看過一次。

## 11. 更新版本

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
python3 -m venv .venv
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

看到「退回上一版了」之後啟動：

```sh
sh ~/mir/post-restart.sh
```

舊資料夾改回 `~/mir` 這個名字後，它裡面的虛擬環境就可以直接用，不用重裝。
退回後用的資料庫，是更新那一刻的伺服器資料庫。新版本執行期間寫入的資料留在 `~/mir-bad/data/`，
更新前的備份在 `~/mir-db-backups/`。這些都不要刪。

## 12. 以後如果要在伺服器上跑蒐集流程

目前伺服器只顯示資料，不蒐集、不呼叫 AI。
以後如果要在伺服器上執行 `python -m mir run`，要先處理：

- `.env` 加上 `DATABASE_URL=sqlite:///data/mir.db`。
  不加的話，蒐集流程用的是預設的 `~/mir/mir.db`，儀表板讀的是 `data/mir.db`，兩邊對不起來。
  指令要在 `~/mir` 資料夾裡執行。
- 那時才需要放 AI 和搜尋的 API key。
- 蒐集流程需要完整的關鍵字清單 Excel，但目前的決定是 Excel 不上伺服器。要在伺服器上蒐集，
  得先重新決定這一點。資料怎麼到伺服器：**s23 決定**。
