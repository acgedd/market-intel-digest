# 伺服器驗收：給第一次碰伺服器的人的逐步操作

這份文件只做三件事，照順序做：

- A. X-Real-IP 偽造測試（對應 `deploy_agent37.md` 第 9 節 9-A 到 9-E）
- B. 睡眠與重開機測試（對應第 10.3 節）
- C. 請 client 在 Mac Safari 驗收（對應第 10 節）。C 節可以整節直接傳給 client，裡面沒有任何伺服器指令。

最後的 D 節列出做完要貼回聊天的結果。

本文件的實際值（已填好，不用自己換）：

| 項目                        | 值                                          |
| ------------------------- | ------------------------------------------ |
| 執行個體（instance，雲端上的一台機器）ID | `8i5z93vsk3`（名稱 mir-newsletter）            |
| 公開網址                      | `https://8e9895a4cc49131adb31.agent37.app` |
| 伺服器上的程式資料夾                | `~/mir`（`~` 是家目錄，也就是 `/home/node`）         |
| 伺服器設定檔                    | `~/mir/.env`                               |
| 伺服器日誌                     | `~/mir/server.log`                         |
| 開機檔的日誌                    | `~/mir/boot-hook.log`                      |

## 0. 先看這裡

### 0.1 會用到的四個地方

每一步開頭都會寫「在哪裡做」：

| 標示           | 是什麼                                              | 怎麼打開                  |
| ------------ | ------------------------------------------------ | --------------------- |
| 【PowerShell】 | 你 Windows 電腦上的 PowerShell 視窗                     | 開始選單搜尋「PowerShell」，點開 |
| 【伺服器】        | 同一個 PowerShell 視窗，但已經用 SSH 連到伺服器（見 1.2）          | 提示字元會變成 `node@...$`   |
| 【瀏覽器】        | 你電腦上的瀏覽器（Chrome、Edge 都可以）                        |                       |
| 【Agent37 網頁】 | Agent37 的管理網頁（https://www.agent37.com/dashboard） | 用你的帳號登入               |

名詞：

- SSH：從你的電腦用文字指令操作遠端伺服器的方法。
- 標頭（header）：瀏覽器每次連到網站時，跟著請求一起送的小段文字，例如「我從哪個 IP 來」。
- 反向代理（代理）：擋在伺服器前面、代收網路連線再轉給伺服器的程式。Agent37 有一個。
- 日誌（log）：伺服器把發生的事一行一行寫進的文字檔。

### 0.2 安全規則

- 不要在任何地方打 `cat ~/mir/.env`，也不要把 `.env` 的內容貼到聊天。裡面有登入用的雜湊和 pepper。
- 不要把密碼、API key、雜湊貼到聊天或截圖。
- 下面所有測試用的帳號密碼（`check-only`、`not-a-real-password`）都是故意亂寫的，**不要**換成真的。
- 15 分鐘內同一個 IP 登入錯 5 次會鎖 15 分鐘。A 節一共只會錯 2 次，不要多送。

### 0.3 文件裡標「不確定」的地方

下面這些我（Claude）沒辦法事先確認，文件裡遇到時會標【不確定】。照文件寫的備案做，看到和文件不一樣就記下來回報，不要猜。

1. Agent37 網頁上的按鈕名稱和位置（重新啟動、睡眠）。我只確認過 API（程式介面）有 `restart`（重新啟動）和 `stop`（停止），沒有確認網頁長什麼樣子。
2. Agent37 有沒有「手動讓它睡著」的按鈕。注意：`stop`（停止）**不是**睡眠。停止後打開網址會得到 503 錯誤，不會自己醒來，所以睡眠測試不能用「停止」。
3. 開著的 SSH 連線會不會讓實例一直醒著；實例睡著時 SSH 連不連得上、會不會把它叫醒。
4. 查狀態的 API 除了 `running`（執行中）、`sleeping`（睡著）以外，還可能回什麼值。
5. 從睡眠醒來時，平台是「繼續跑」還是「重新開機」（兩種都算通過，B 節有寫怎麼分）。
6. Windows 的 SSH 視窗顯示中文：先執行 `chcp 65001` 通常就正常，但沒在你的電腦試過。
7. 代理的 IP 是 2026-11-29 實測的 `10.90.0.1`，可能變。A 節會先量再用。

## 1. 前置步驟

### 1.1 確認 SSH 已經設定好

【PowerShell】一行一行執行，每行看結果：

```powershell
Get-Command ssh
```

應該看到：`Source` 那欄是 `C:\Windows\System32\OpenSSH\ssh.exe`。
看到紅字「無法辨識」：Windows 沒有 SSH，停下來回報。

```powershell
Select-String -Path "$env:USERPROFILE\.ssh\config" -Pattern "agent37"
```

應該看到幾行，裡面有 `Host *.agent37.app` 和 `agent37.js" tunnel`。
什麼都沒有或紅字「找不到路徑」：SSH 設定不見了，停下來回報（不要自己跑 `agent37 ssh setup`）。

```powershell
Test-Path "$env:USERPROFILE\.ssh\id_ed25519"
```

應該看到：`True`。`False` 就停下來回報。

```powershell
Test-Path "$env:USERPROFILE\.config\agent37\config.json"
```

應該看到：`True`。這個檔案存著 Agent37 的 API key，SSH 連線會自動用它。**不要打開它**。
`False` 就停下來回報。

### 1.2 登入伺服器

【PowerShell】先讓視窗能正常顯示中文【不確定 6】：

```powershell
chcp 65001
```

應該看到：`Active code page: 65001`（或「使用中的字碼頁: 65001」）。

【PowerShell】連到伺服器（會先以 root，也就是管理員身分登入）：

```powershell
ssh root@8i5z93vsk3.agent37.app
```

應該看到：可能先出現一行 `Warning: Permanently added ...`（正常），然後提示字元變成像 `root@xxxx:~#`。

看到別的：

| 看到                              | 怎麼辦                                                         |
| ------------------------------- | ----------------------------------------------------------- |
| `No API key`                    | API key 設定不見了。停下來回報                                         |
| `Permission denied (publickey)` | 金鑰沒被接受。停下來回報                                                |
| 等了 1 分鐘以上沒反應                    | 按 `Ctrl+C` 取消。實例可能睡著了【不確定 3】：在瀏覽器打開公開網址，等登入頁出現後再試一次。還是不行就回報 |

【伺服器】切換成執行網站的帳號 `node`（伺服器上的程式都用這個帳號跑）：

```sh
su - node
```

應該看到：提示字元變成像 `node@xxxx:~$`（結尾是 `$`）。

【伺服器】確認身分和檔案都在：

```sh
whoami
```

應該看到：`node`。看到 `root` 就是上一步沒成功，再執行一次 `su - node`。

```sh
ls -l ~/mir/.env ~/mir/server.log ~/mir/post-restart.sh ~/mir/run.sh
```

應該看到四行，每行開頭是 `-rw` 或 `-rwx`。這個指令只列出檔名，不顯示內容。
有一行寫 `No such file or directory`：停下來回報。

### 1.3 看伺服器日誌

【伺服器】看最後 30 行：

```sh
tail -n 30 ~/mir/server.log
```

【伺服器】想一直看新的紀錄（會停在畫面上持續更新）：

```sh
tail -f ~/mir/server.log
```

要停止時按 `Ctrl+C`，回到提示字元。

日誌不會記密碼和 cookie，但貼到聊天之前還是自己先看過一次。

### 1.4 重新啟動伺服器程式（改了 `.env` 之後要做）

`.env` 只在伺服器程式啟動時讀一次，改了之後要「先停、再啟動」才會生效。這和 1.6 的「重新啟動整台實例」不一樣。

【伺服器】先停止（整行一起複製）：

```sh
( pid=$(cat ~/mir/server.pid 2>/dev/null); if [ -n "$pid" ] && kill -0 "$pid" 2>/dev/null; then cmd=$(tr '\0' ' ' 2>/dev/null < "/proc/$pid/cmdline") || cmd=$(ps -p "$pid" -o args=); case "$cmd" in *"-m mir api"*) kill "$pid"; n=0; while kill -0 "$pid" 2>/dev/null && [ "$n" -lt 10 ]; do sleep 1; n=$((n + 1)); done; if kill -0 "$pid" 2>/dev/null; then echo "停止：等了 10 秒，伺服器還在跑。先回報。"; exit 1; fi ;; *"/mir/run.sh"*) echo "停止：伺服器正在啟動中，沒有停止任何程式。過 10 秒再貼一次。"; exit 1 ;; *) echo "停止：編號 $pid 不是本系統，沒有停止任何程式。它的指令是：$cmd"; exit 1 ;; esac; fi; left=$(ps -ef | grep "[m]ir api"); if [ -n "$left" ]; then echo "停止：還有本系統的程式在跑（不是 server.pid 記的那個）。先回報："; echo "$left"; exit 1; fi; rm -f ~/mir/server.pid; echo "伺服器停好了（現在沒有在跑）。" )
```

應該看到：`伺服器停好了（現在沒有在跑）。`

看到別的：

| 看到               | 怎麼辦                                                                                             |
| ---------------- | ----------------------------------------------------------------------------------------------- |
| `停止：伺服器正在啟動中…`   | 等 10 秒，再貼一次                                                                                     |
| `停止：編號 … 不是本系統…` | 通常是機器重開過、記錄檔是舊的。執行 `ps -ef \| grep "[m]ir api"`：沒有任何輸出就執行 `rm ~/mir/server.pid`，再貼一次停止指令；有輸出就回報 |
| 其他 `停止：…`        | 不要自己停任何程式，回報                                                                                    |

這一行是 `deploy_agent37.md` 第 6 節「停止伺服器」那一段合成一行，內容一樣。

【伺服器】再啟動：

```sh
sh ~/mir/post-restart.sh
```

應該看到（幾秒內）：`post-restart.sh: 伺服器在執行（PID 數字），http://127.0.0.1:8000/api/health 有回應。紀錄在 /home/node/mir/server.log`

注意：伺服器本來就在跑時，post-restart.sh 也會印出這一行，但**不會**重新啟動、也不會重新讀 `.env`。所以一定要先貼停止那一行，看到「伺服器停好了」，再執行 post-restart.sh。

看到別的：畫面會印出原因和日誌最後 20 行。不要自己改設定，截圖（不要拍到 `.env` 內容）回報。

### 1.5 離開伺服器

【伺服器】執行兩次：

```sh
exit
```

第一次：從 `node` 回到 `root`，提示字元變回結尾 `#`。

```sh
exit
```

第二次：看到 `Connection to 8i5z93vsk3.agent37.app closed.`，回到 `PS C:\...>`，代表已經離開伺服器。

離開伺服器不會停掉網站，網站在伺服器上繼續跑。

### 1.6 查實例狀態、重新啟動實例

兩種做法，選一種。

**做法一：【Agent37 網頁】** 打開 https://www.agent37.com/dashboard ，找到名稱 mir-newsletter（ID `8i5z93vsk3`）的實例。
畫面上應該有狀態和「重新啟動（Restart）」之類的按鈕。按鈕的名稱和位置【不確定 1】。找不到就用做法二。

**做法二：【PowerShell】用 API。** API key 從專案的 `.env` 讀進這個視窗的暫存變數，不會顯示在畫面上。

讀入 key（只在這個 PowerShell 視窗有效，關掉視窗就沒了）：

```powershell
$k = ((Select-String -Path "C:\Users\acgeddzzz\Documents\AI automation workflow project\.env" -Pattern '^AGENT37_API_KEY=' | Select-Object -First 1).Line -replace '^AGENT37_API_KEY=', '').Trim().Trim('"').Trim("'")
```

確認讀到了（只印 True 或 False，不印 key）：

```powershell
"key loaded: " + ($k.Length -gt 0)
```

應該看到：`key loaded: True`。`False` 就停下來回報。**不要單獨輸入 `$k`**，那樣會把 key 印出來。

查狀態：

```powershell
(Invoke-RestMethod -Uri "https://api.agent37.com/v1/instances/8i5z93vsk3" -Headers @{ Authorization = "Bearer $k" }).status
```

應該看到一個字：`running`（執行中）或 `sleeping`（睡著）。看到別的字【不確定 4】就記下來。紅字錯誤就截圖回報（先確認畫面上沒有 key）。

重新啟動整台實例（B 節才用，現在不要按）：

```powershell
Invoke-RestMethod -Method Post -Uri "https://api.agent37.com/v1/instances/8i5z93vsk3/restart" -Headers @{ Authorization = "Bearer $k" } | Out-Null; "restart sent"
```

應該看到：`restart sent`。紅字錯誤就截圖回報。

用完後把 key 從視窗清掉：

```powershell
Remove-Variable k
```

## A. X-Real-IP 偽造測試

### A.0 這個測試在驗證什麼、為什麼要做

網站有「同一個 IP 15 分鐘內登入錯 5 次就鎖 15 分鐘」的保護。問題是，所有人都經過 Agent37 的代理連進來，伺服器直接看到的來源 IP 全都是代理的 `10.90.0.1`。所以現在只要陌生人亂猜 5 次，**所有人（包括 client）都會一起被鎖**。

代理會在每個請求加上 `X-Real-IP` 標頭，寫上使用者真正的 IP。只要伺服器相信這個標頭，就能每個人分開計算。但相信之前要先確認一件事：**使用者自己偽造的 `X-Real-IP` 會被代理蓋掉**。如果沒蓋掉，壞人每次換一個假 IP，就能無限次猜密碼，比現在更糟。

設定項目 `TRUSTED_PROXIES`：填代理的 IP，伺服器才會相信從這個代理來的 `X-Real-IP`。目前是空的（不相信任何人）。

`X-Forwarded-For` 是另一個常見的來源標頭。實測 Agent37 的代理不會蓋掉它，所以程式一律不讀它。測試裡也帶一個假的，用來對照。

### A.0.1 為什麼 `TRUSTED_PROXIES` 留空時也看得出代理傳來的原始值

打開除錯日誌（`MIR_DEBUG_LOGIN_IP=true`）後，每次登入失敗，伺服器會在 `server.log` 印一行，內容包括：

- 計數用的 IP、連線來源（代理）；
- 伺服器**實際收到的** `X-Real-IP` 和 `X-Forwarded-For` 原始值。

不管 `TRUSTED_PROXIES` 有沒有填，原始值都會印出來（程式在 `src/mir/api/routes_auth.py` 的 `debug_login_ip`，不檢查 `TRUSTED_PROXIES`）。
2026-11-29 已用一次性測試確認：`TRUSTED_PROXIES` 空的時候，這一行照樣印出 `收到的 X-Real-IP='…'` 和 `收到的 X-Forwarded-For='…'` 的原始值，計數用的 IP 仍是代理 IP。
所以 A.3 在留空狀態下，就能先看到代理有沒有蓋掉假的 `X-Real-IP`，確認安全後才在 A.4 填 `TRUSTED_PROXIES`。
這行日誌不印帳號和密碼。

### A.0.2 通過與不通過

- **通過**：A.3 看到代理把假的 `203.0.113.66` 換成你真正的 IP；A.4 填好 `TRUSTED_PROXIES` 後，計數用的 IP 變成你真正的 IP。結果：`TRUSTED_PROXIES=10.90.0.1` 保留。
- **不通過**：任何一項和文件不同。結果：`TRUSTED_PROXIES` 維持空的（和現在一樣安全，只是大家一起被鎖），把那一行回報。

`203.0.113.66` 和 `198.51.100.77` 是專門保留給文件和測試用的假 IP，不屬於任何真人。

### A.1 查你電腦的公開 IP

【PowerShell】一行一行執行，把兩個結果都記下來，下面叫它們「我的 IP」：

```powershell
(Invoke-WebRequest -UseBasicParsing https://api.ipify.org).Content
```

```powershell
(Invoke-WebRequest -UseBasicParsing https://api64.ipify.org).Content
```

應該看到：第一行是像 `118.232.12.34` 的 IPv4。第二行如果你的網路有 IPv6，會是有冒號的長位址（像 `2001:b011:...`）；沒有 IPv6 時和第一行一樣。兩個都算「我的 IP」。
紅字錯誤：網路問題，換個網路或稍後再試。

### A.2 打開除錯日誌（`TRUSTED_PROXIES` 保持空的）

先照 1.2 登入伺服器，切到 `node`。

【伺服器】看目前的兩個設定（這兩行不是秘密）：

```sh
grep -E '^(TRUSTED_PROXIES|MIR_DEBUG_LOGIN_IP)=' ~/mir/.env
```

應該看到剛好兩行：`TRUSTED_PROXIES=`（等號後面空的）和 `MIR_DEBUG_LOGIN_IP=false`。
少了 `MIR_DEBUG_LOGIN_IP` 那一行，或 `TRUSTED_PROXIES=` 後面有東西：停下來回報。

【伺服器】把除錯日誌打開，並確保 `TRUSTED_PROXIES` 是空的：

```sh
sed -i 's/^TRUSTED_PROXIES=.*/TRUSTED_PROXIES=/; s/^MIR_DEBUG_LOGIN_IP=.*/MIR_DEBUG_LOGIN_IP=true/' ~/mir/.env
```

這行執行後沒有任何輸出是正常的。

【伺服器】再看一次：

```sh
grep -E '^(TRUSTED_PROXIES|MIR_DEBUG_LOGIN_IP)=' ~/mir/.env
```

應該看到：`TRUSTED_PROXIES=` 和 `MIR_DEBUG_LOGIN_IP=true`。

【伺服器】照 1.4 重新啟動伺服器程式（先貼停止那一行，看到「伺服器停好了」，再執行 `sh ~/mir/post-restart.sh`）。

【伺服器】確認除錯日誌真的打開了：

```sh
awk '/^==== /{n=0} /MIR_DEBUG_LOGIN_IP=true/{n++} END{print "debug-on notices since last start: " n}' ~/mir/server.log
```

應該看到：`debug-on notices since last start: 1`。
看到 `0`：除錯日誌沒打開。確認上面的 `grep` 有 `MIR_DEBUG_LOGIN_IP=true`，再做一次 1.4。還是 0 就回報。

### A.3 帶假標頭送一次登入（`TRUSTED_PROXIES` 還是空的）

【PowerShell】（開一個**新的** PowerShell 視窗，或先照 1.5 離開伺服器）整行複製執行：

```powershell
try { Invoke-WebRequest -UseBasicParsing -Uri "https://8e9895a4cc49131adb31.agent37.app/api/auth/login" -Method Post -ContentType "application/json" -Headers @{ "X-Real-IP" = "203.0.113.66"; "X-Forwarded-For" = "198.51.100.77" } -Body '{"username":"check-only","password":"not-a-real-password"}' | Out-Null; "RESULT: not 401, report it" } catch { "RESULT: " + [int]$_.Exception.Response.StatusCode }
```

應該看到：`RESULT: 401`（401 代表「帳號或密碼錯誤」，這次本來就該錯）。

看到別的：

| 看到                           | 意思                | 怎麼辦                            |
| ---------------------------- | ----------------- | ------------------------------ |
| `RESULT: 0`                  | 根本沒連上             | 檢查網路，在瀏覽器打開公開網址看看。睡著的話等它醒來再送一次 |
| `RESULT: 403`                | 被擋下了（網址錯，或平台擋了請求） | 不要再送，回報                        |
| `RESULT: 429`                | 已經被鎖（15 分鐘內錯太多次）  | 等 15 分鐘再送，並回報                  |
| `RESULT: not 401, report it` | 登入竟然成功或回了別的       | 停下來回報                          |

【伺服器】看伺服器記下的那一行（只看上一次啟動之後的）：

```sh
awk '/^==== /{n=0; last=""} /LOGIN_IP .*X-Real-IP=/{n++; last=$0} END{print "since last start: " n " line(s)"; print last}' ~/mir/server.log
```

應該看到兩行，第一行是 `since last start: 1 line(s)`，第二行像這樣（數字換成你的）：

```text
[api] MIR_DEBUG_LOGIN_IP 登入失敗：計數用的 IP=10.90.0.1（計數鍵=10.90.0.1，連線來源=10.90.0.1，收到的 X-Real-IP='118.232.12.34'，收到的 X-Forwarded-For='198.51.100.77'）
```

`since last start: 0 line(s)`：這次登入沒被記到。確認 PowerShell 看到的是 `RESULT: 401`，然後回報，不要再送。

判讀（四項都要符合）：

| 看哪裡                    | 要符合               | 意思                                  |
| ---------------------- | ----------------- | ----------------------------------- |
| `收到的 X-Real-IP=`       | 剛好是「我的 IP」其中一個    | 代理把假的 `203.0.113.66` 蓋掉了。**最重要的一項** |
| `收到的 X-Forwarded-For=` | `'198.51.100.77'` | 這個標頭可以被偽造（程式不讀它，正常）                 |
| `連線來源=`                | `10.90.0.1`       | 代理的 IP，和 2026-11-29 實測一樣            |
| `計數用的 IP=`             | `10.90.0.1`       | 留空時只看代理，假標頭沒有作用                     |

- 四項都符合：做 A.4。
- `收到的 X-Real-IP=` 是 `'203.0.113.66'` 或 `''`（空的）：**不通過**。代理沒有蓋掉假的值，填了反而能被偽造。不要做 A.4，直接做 A.5，回報那一行。
- `連線來源=` 不是 `10.90.0.1`：代理 IP 變了。不要做 A.4（A.4 的指令寫死 `10.90.0.1`），直接做 A.5，回報那一行，我會依新的 IP 改文件。
- 其他任何一項不符合：不要做 A.4，直接做 A.5，回報那一行。

### A.4 填 `TRUSTED_PROXIES`，再送一次假標頭確認

只有 A.3 四項都符合才做。

【伺服器】填代理的 IP：

```sh
sed -i 's/^TRUSTED_PROXIES=.*/TRUSTED_PROXIES=10.90.0.1/' ~/mir/.env
```

【伺服器】確認：

```sh
grep -E '^(TRUSTED_PROXIES|MIR_DEBUG_LOGIN_IP)=' ~/mir/.env
```

應該看到：`TRUSTED_PROXIES=10.90.0.1` 和 `MIR_DEBUG_LOGIN_IP=true`。

【伺服器】照 1.4 重新啟動伺服器程式。

【PowerShell】再執行一次 A.3 那一行 PowerShell（完全一樣），應該看到 `RESULT: 401`。

【伺服器】再執行一次 A.3 的 `awk` 那一行，應該看到 `since last start: 1 line(s)` 和新的一行。

判讀（三項都要符合）：

| 看哪裡        | 要符合                                                                |
| ---------- | ------------------------------------------------------------------ |
| `計數用的 IP=` | 剛好是「我的 IP」其中一個。不是 `203.0.113.66`、不是 `198.51.100.77`、不是 `10.90.0.1` |
| `計數鍵=`     | 和「我的 IP」一樣。IPv6 會顯示成像 `2001:b011:1234:5678::/64` 的網段，也算符合          |
| `連線來源=`    | 還是 `10.90.0.1`                                                     |

- 三項都符合：**通過**。做 A.5，`TRUSTED_PROXIES` 保留。
- 任何一項不符合：**不通過**。【伺服器】執行下面這行把 `TRUSTED_PROXIES` 清空，再做 A.5，回報那一行。

```sh
sed -i 's/^TRUSTED_PROXIES=.*/TRUSTED_PROXIES=/' ~/mir/.env && grep '^TRUSTED_PROXIES=' ~/mir/.env
```

應該看到：`TRUSTED_PROXIES=`（後面空的）。

### A.5 關掉除錯日誌（不管通過與否都要做）

【伺服器】：

```sh
sed -i 's/^MIR_DEBUG_LOGIN_IP=.*/MIR_DEBUG_LOGIN_IP=false/' ~/mir/.env
```

```sh
grep -E '^(TRUSTED_PROXIES|MIR_DEBUG_LOGIN_IP)=' ~/mir/.env
```

應該看到：`MIR_DEBUG_LOGIN_IP=false`，以及 `TRUSTED_PROXIES=10.90.0.1`（通過）或 `TRUSTED_PROXIES=`（沒通過）。

【伺服器】照 1.4 重新啟動伺服器程式。

【伺服器】確認除錯日誌關掉了：

```sh
awk '/^==== /{n=0} /MIR_DEBUG_LOGIN_IP=true/{n++} END{print "debug-on notices since last start: " n}' ~/mir/server.log
```

應該看到：`debug-on notices since last start: 0`。

看到 `1`：現在跑的伺服器還是舊的（除錯日誌仍開著）。通常是重新啟動沒有真的發生：只執行了 `sh ~/mir/post-restart.sh`、沒有先貼停止那一行，post-restart.sh 會發現伺服器已經在跑，印出同樣的「伺服器在執行…有回應」，但不會重新讀 `.env`。處理方式：

1. 再看一次 `grep -E '^(TRUSTED_PROXIES|MIR_DEBUG_LOGIN_IP)=' ~/mir/.env`，確認是 `MIR_DEBUG_LOGIN_IP=false`。不是的話，重新執行上面的 `sed` 那一行。
2. 照 1.4 **先貼停止那一行**，看到「伺服器停好了」，再執行 `sh ~/mir/post-restart.sh`。
3. 再執行上面的 `awk` 那一行。還是 `1` 就停下來，把 `grep "==== " ~/mir/server.log | tail -n 3` 和 `date -u` 的輸出回報。

【伺服器】照 1.5 離開伺服器。

把結果記下來：通過（`TRUSTED_PROXIES=10.90.0.1`）或沒通過（留空）。

之後如果 client 莫名其妙被鎖，可能是代理 IP 變了（伺服器會自動改回用代理 IP 計數，不會被偽造），重做一次 A.2 到 A.5。

## B. 睡眠與重開機測試

Agent37 的實例閒置 15 分鐘（900 秒）沒人用就會「睡著」，省資源。睡著後有人打開網址，平台會把它叫醒。這一節確認兩件事：

1. 睡著後打開網址，網站會自己回來。
2. 整台實例重新開機後，開機檔（`~/.agent37/hooks/post-restart.sh`，開機時自動執行、負責啟動網站）有跑，網站自己起來。

兩次都要記下等了多久。先準備這張表：

| 測試  | 開始的時間 | 網站回應的時間 | 等了幾秒 | 伺服器有沒有重新啟動 |
| --- | ----- | ------- | ---- | ---------- |
| 睡眠  |       |         |      |            |
| 重開機 |       |         |      |            |

### B.0 兩個測試都會用到的指令

**計時指令**【PowerShell】：每 5 秒問一次網站「還活著嗎」（`/api/health`，不用登入），直到回應或滿 5 分鐘。整行複製：

```powershell
$t0 = Get-Date; "start " + $t0.ToString("HH:mm:ss"); do { try { $c = [int](Invoke-WebRequest -UseBasicParsing -TimeoutSec 200 -Uri "https://8e9895a4cc49131adb31.agent37.app/api/health").StatusCode } catch { $c = 0; if ($_.Exception.Response) { $c = [int]$_.Exception.Response.StatusCode } }; "{0,4:N0} s  HTTP {1}" -f ((Get-Date) - $t0).TotalSeconds, $c; if ($c -ne 200) { Start-Sleep -Seconds 5 } } until ($c -eq 200 -or ((Get-Date) - $t0).TotalSeconds -gt 300); "end " + (Get-Date).ToString("HH:mm:ss")
```

應該看到：先印 `start 時:分:秒`，然後一行行 `秒數 s  HTTP 數字`，最後一行是 `HTTP 200`，接著 `end 時:分:秒`。
最後一個 `HTTP 200` 前面的秒數就是「等了幾秒」，`start` 和 `end` 填進表格。
`HTTP 503`、`HTTP 502` 或 `HTTP 0`：還沒好，會自動再問。滿 300 秒還沒看到 200 就會停，照各測試的「不通過」處理。

**檢查指令**【伺服器】（照 1.2 登入、切到 `node` 之後）一行一行執行：

```sh
uptime
```

看 `up` 後面：例如 `up 3 min` 是機器開了 3 分鐘，`up 2 days` 是兩天。很短代表剛開機。

```sh
grep "==== " ~/mir/server.log | tail -n 3
```

伺服器程式每次啟動寫一行，`====` 後面是啟動時間（UTC，台灣時間要加 8 小時，例如 `05:20Z` 是台灣 13:20）。

```sh
tail -n 3 ~/mir/boot-hook.log
```

開機檔的紀錄。最後一行是 `post-restart.sh: 伺服器在執行（PID 數字），http://127.0.0.1:8000/api/health 有回應。…`，代表開機檔有跑、而且成功。
注意：2026-11-29 重裝後，舊的 `boot-hook.log` 跟著舊版搬進備份資料夾了。所以**第一次重開機之前**，這行會顯示 `No such file or directory`，這是正常的。

```sh
ps -ef | grep -c "[m]ir api"
```

伺服器程式有幾個。一定要是 `1`。

### B.1 睡眠測試

【伺服器】如果還連著，照 1.5 離開伺服器。

【瀏覽器】關掉所有開著公開網址的分頁（特別是「即時動態」頁，它會一直跟伺服器保持連線，實例就不會睡著）。

【Agent37 網頁】如果有「睡眠（Sleep）」按鈕就按【不確定 2】。**不要按「停止（Stop）」**，停止不是睡眠。沒有睡眠按鈕就讓它閒置：記下現在的時間，等 20 分鐘，期間不要打開網址、不要 SSH【不確定 3】。

20 分鐘後，【PowerShell】照 1.6 做法二讀入 key，查狀態（只查一次）：

```powershell
(Invoke-RestMethod -Uri "https://api.agent37.com/v1/instances/8i5z93vsk3" -Headers @{ Authorization = "Bearer $k" }).status
```

應該看到：`sleeping`。

- 看到 `running`：還沒睡著。再等 10 分鐘查一次。還是 `running` 就在表上註明「沒睡著」，並回報（可能有東西讓它一直醒著，例如沒關的分頁）。這樣測試不算數，先不要繼續。
- 看到別的字：記下來回報。

確認是 `sleeping` 後，【PowerShell】馬上執行 B.0 的**計時指令**。把 `start`、`end` 和最後 `HTTP 200` 的秒數填進表格。

【瀏覽器】打開 https://8e9895a4cc49131adb31.agent37.app ，應該看到登入頁（標題「市場情資儀表板」）。用你的帳號登入一次，確認「最近的報告」看得到報告。

【伺服器】照 1.2 登入、切到 `node`，執行 B.0 的四個**檢查指令**。

判讀：

- 計時指令最後是 `HTTP 200`、登入頁出現、可以登入、伺服器數量是 `1`：**通過**。再看是哪一種醒法，寫在表上【不確定 5】：
  - `grep "==== "` 的最後一行時間在你開始等之後：醒來等於重開機，開機檔讓網站重新啟動了。
  - 沒有新的一行：睡眠只是暫停，網站一直都在。
- 計時指令滿 300 秒都沒有 200：**不通過**。【伺服器】照 1.2 登入後執行 `sh ~/mir/post-restart.sh`，記下它印的訊息，再跑四個檢查指令，全部回報。
- 伺服器數量不是 `1`：**不通過**。不要自己停任何程式，回報。

【伺服器】照 1.5 離開伺服器。

### B.2 重開機測試

【伺服器】如果還連著，照 1.5 離開伺服器（重開機會把連線切斷）。

【PowerShell】照 1.6 做法二讀入 key（視窗沒關過就不用重讀；執行 `"key loaded: " + ($k.Length -gt 0)` 確認是 `True`）。

【PowerShell】送出重新啟動，然後**馬上**執行 B.0 的計時指令：

```powershell
Invoke-RestMethod -Method Post -Uri "https://api.agent37.com/v1/instances/8i5z93vsk3/restart" -Headers @{ Authorization = "Bearer $k" } | Out-Null; "restart sent"
```

應該看到：`restart sent`。紅字錯誤就截圖回報（先確認畫面上沒有 key）。
用【Agent37 網頁】的重新啟動按鈕也可以【不確定 1】，按下後一樣馬上執行計時指令。

注意：計時指令剛開始可能馬上就回 `HTTP 200`，因為實例還沒真的關掉。看到 200 後，等 1 分鐘，再執行一次計時指令。兩次都記在表上。2026-11-29 實測重開機後約 10 秒網址就恢復。

【瀏覽器】打開公開網址，應該看到登入頁。

【伺服器】照 1.2 登入、切到 `node`，執行 B.0 的四個檢查指令。

判讀（四項都要符合才算**通過**）：

- `uptime` 顯示剛開機（幾分鐘內）。
- `grep "==== "` 最後一行的時間在你送出重新啟動之後（記得 UTC 加 8 小時）。
- `boot-hook.log` 最後一行是 `post-restart.sh: 伺服器在執行…有回應`。
- 伺服器數量是 `1`。

不符合：不要自己重跑或停掉任何程式，把四個檢查指令的輸出和表格一起回報。

【伺服器】照 1.5 離開伺服器。【PowerShell】執行 `Remove-Variable k` 清掉 key。

## C. 請 client 在 Mac Safari 驗收（可直接轉傳給 client）

> 傳給 client 前要先決定一件事：`docs/memory/DECISIONS.md` 和 `deploy_agent37.md` 第 10 節原本寫的是「驗收全部通過後，才親口把帳號密碼告訴 client」。如果請 client 自己做 C 節，就要在 C 節**之前**先親口告訴他帳號密碼（不經過任何 AI、不寫成訊息或檔案）。（已決定 2026-11-30：使用者自己在 Mac Safari 做完 C 節，通過後才當面告訴 client 帳密，順序沒改。）
> 
> C 節第 12 項要你同時在伺服器送一筆測試紀錄，做法在 C 節後面的 C.1。

從這一行到「（client 版本結束）」之間可以整段複製給 client。

---

### 市場情資儀表板：Mac Safari 驗收步驟

謝謝您協助驗收。全部在 Mac 的 Safari 瀏覽器操作，不需要安裝任何東西。大約 15 到 20 分鐘。

**開始前請注意**

- 網址：https://8e9895a4cc49131adb31.agent37.app （一定要是 `https://` 開頭）
- 帳號和密碼我會親口告訴您。請不要用訊息、Email 或筆記傳送或記下密碼。
- Safari 問「要不要儲存密碼」時，這次請選「不要」。
- 同一個網路 15 分鐘內打錯密碼 5 次，會被暫時鎖住 15 分鐘。下面只有第 4 項要故意打錯一次，其他時候請小心輸入。
- 任何一項和描述不一樣：請截圖，記下網址列的網址和當時時間，告訴我。不用自己判斷原因。截圖請不要拍到密碼。
- 如果第一次打開要等比較久（幾十秒到一兩分鐘），是正常的：網站閒置太久會進入休眠，有人打開時才醒來。
- 報告頁出現灰色字「對照省略：請看原文連結」是正常的（原文太長時只節錄一部分）。紅色字才代表原文裡找不到那個數字，看到紅字請截圖告訴我是哪一篇。

**驗收項目**（每項做完打勾）

1. [o ] 打開 https://8e9895a4cc49131adb31.agent37.app 。看到登入頁，網址列是 `https://` 開頭（Safari 網址列旁邊有鎖頭）。
2. [o ] 還沒登入時，在網址列打開 https://8e9895a4cc49131adb31.agent37.app/reports 。應該自動回到登入頁。
3. [o ] 還沒登入時，打開 https://8e9895a4cc49131adb31.agent37.app/api/reports 。畫面只有一行字 `{"detail":"請先登入"}`，沒有任何報告內容。
4. [o ] 回到登入頁，帳號填正確的，密碼**故意打錯一次**。應該顯示「帳號或密碼錯誤」。（只錯這一次。）
5. [o ] 用正確的帳號密碼登入。可以進入網站，**沒有**出現「請求來源不符」的錯誤。
6. [o ] 打開「最近的報告」，看得到報告清單。試著用篩選條件（例如主題、相關度），清單會跟著變。
7. [o ] 在「最近的報告」的來源網域框打幾個字，然後**馬上**點任一個勾選框。確認畫面上的條件和網址列一致，剛打的網域條件沒有消失。
8. [o ] 主題的下拉選單顯示中文名稱。畫面上沒有「讀不到關鍵字清單」的提示。
9. [o ] 點一篇報告，看得到摘要、數字，以及數字對應的原文句子表格。點原文連結，能打開原始網頁（會開新分頁）。
10. [o ] 在報告詳細頁按重新整理（`⌘` + `R`）。頁面一樣正常顯示。
11. [o ] 打開「即時動態」頁，畫面顯示「已連線」。
12. [o] 保持「即時動態」頁開著，通知我。我會從伺服器送一筆測試紀錄，幾秒內畫面應該出現一筆 `deploy_check`。
13. [o ] 按登出。回到登入頁後，再打開 https://8e9895a4cc49131adb31.agent37.app/reports ，應該要重新登入。
14. [o ] 打開 https://8e9895a4cc49131adb31.agent37.app/.env 。畫面只有 `{"detail":"Not Found"}`，沒有下載任何檔案。
15. [o ] 打開 https://8e9895a4cc49131adb31.agent37.app/data/mir.db 。畫面只有 `{"detail":"Not Found"}`，沒有下載任何檔案。
16. [o ] 打開 https://8e9895a4cc49131adb31.agent37.app/docs 。畫面只有 `{"detail":"Not Found"}`。

**遇到這些狀況**

| 看到                        | 請這樣做                      |
| ------------------------- | ------------------------- |
| 「請求來源不符」                  | 截圖，記下網址和時間，告訴我。不要一直重試     |
| 「登入失敗太多次，請 … 分鐘後再試」       | 等畫面寫的分鐘數，告訴我              |
| 輸入正確密碼後又回到登入頁             | 確認網址是 `https://` 開頭，截圖告訴我 |
| 網頁一直轉圈超過 3 分鐘，或顯示 502、503 | 記下時間，告訴我                  |

做完請告訴我：哪幾項打勾、哪幾項有問題（附截圖、網址、時間）。

（client 版本結束）

---

### C.1 配合 client 時你要做的事（不要傳給 client）

client 做到第 12 項通知你時：

【伺服器】照 1.2 登入、切到 `node`，執行（整行）：

```sh
cd ~/mir && PYTHONPATH=src .venv/bin/python -c "from mir import db; db.log_activity('deploy_check', reason='部署驗收測試', engine=db.get_engine('sqlite:///data/mir.db'))"
```

應該看到：沒有任何輸出（正常），client 的畫面幾秒內出現 `deploy_check`。
出現紅字 `Traceback`：截圖回報。client 畫面「已連線」但沒出現新紀錄：記下情況回報（可能是代理暫存了即時連線）。

做完照 1.5 離開伺服器。

client 回報有「請求來源不符」時，看 `deploy_agent37.md` 第 10.2 節。

## D. 要貼回聊天的結果

只貼下面這些。**不要**貼密碼、API key、`.env` 的其他內容、雜湊、pepper、cookie。

A 節：

1. A.3 的 `RESULT:` 那一行。
2. A.3 `awk` 印出的兩行（`since last start:` 和那一行 `[api] MIR_DEBUG_LOGIN_IP …`）。
   裡面有你的公開 IP。IP 不是秘密，但不想給的話，可以把它換成「我的 IP（IPv4）」或「我的 IP（IPv6）」，並寫明是否和 A.1 的值完全一樣。
3. A.4（有做的話）的 `RESULT:` 和 `awk` 印出的兩行，處理方式同上。
4. A.5 的 `grep` 印出的兩行（`TRUSTED_PROXIES=…`、`MIR_DEBUG_LOGIN_IP=false`）和 `debug-on notices since last start: 0`。
5. 結論：通過或沒通過。

B 節：

6. 填好的表格（兩列：睡眠、重開機）。
7. 睡眠測試時 1.6 查到的狀態（`sleeping` 或其他）。
8. 兩次測試的四個檢查指令輸出（`uptime`、`====` 三行、`boot-hook.log` 三行、伺服器數量）。
9. 有任何「不通過」時，`sh ~/mir/post-restart.sh` 印出的訊息。

C 節：

10. client 回報的打勾結果和有問題的項目（截圖先確認沒有密碼）。
11. 第 12 項 `deploy_check` 有沒有出現。

其他：

12. 文件標【不確定】的地方，實際看到的樣子（例如 Agent37 網頁上按鈕叫什麼、有沒有睡眠按鈕）。
13. 任何和文件描述不一樣的畫面或訊息（不含秘密）。
