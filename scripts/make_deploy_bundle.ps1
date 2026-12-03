<#
.SYNOPSIS
  Build mir-bundle.tar.gz, the files to upload to the server.

.DESCRIPTION
  Contents: every file tracked by git at HEAD except the list in $ExcludeFromBundle below, the files
  of deploy/ again at the bundle root (run.sh, post-restart.sh, .env.server.example), a freshly
  built web/dist/, data/topic_names.json (topic ID and Chinese name) and data/keywords.json (enabled
  topics, product line anchors, exclusion and query rules; no notes, no disabled topics), both taken
  from the keyword workbook, which itself never goes in, and, for the first launch only, a copy of one report
  database as data/mir.db (SQLite backup API; the copy, never the original, is upgraded with
  "python -m mir.api migrate"; then PRAGMA integrity_check = ok).
  .env, login databases, other databases, uploads/, output/ and data/backups/ never go in; the
  finished file is checked and the script fails if one does. Works in Windows PowerShell 5.1.

.PARAMETER DbPath
  First launch: the report database to ship. Required on purpose: there is no default. On the
  user's PC the real database is mir.db in the project root. It is only read, never changed or
  upgraded: the upgrade happens to the copy that goes into the bundle.

.PARAMETER CodeOnly
  Update: build a bundle without any database, so that unpacking it cannot overwrite the database
  on the server. Use this for every update. Cannot be combined with -DbPath.

.PARAMETER KeywordsPath
  The keyword workbook the topic names and data/keywords.json are made from. Required, no default. Only read.

.PARAMETER OutPath
  Where to write the bundle. Default (dist/ is not in git): dist\mir-bundle.tar.gz, or
  dist\mir-update.tar.gz with -CodeOnly. A given path must end with .tar.gz, its folder must exist,
  and it must not be -DbPath, -KeywordsPath or a file git tracks. An older file there is replaced.

.PARAMETER PythonExe
  Python used for the database copy and the checks. Default: .venv\Scripts\python.exe in the project.

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File scripts\make_deploy_bundle.ps1 -DbPath .\mir.db -KeywordsPath data\keywords.xlsx

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File scripts\make_deploy_bundle.ps1 -CodeOnly -KeywordsPath data\keywords.xlsx
#>
[CmdletBinding(DefaultParameterSetName = 'FirstLaunch')]
param(
    [Parameter(Mandatory = $true, ParameterSetName = 'FirstLaunch')][string]$DbPath,
    [Parameter(Mandatory = $true, ParameterSetName = 'Update')][switch]$CodeOnly,
    [Parameter(Mandatory = $true)][string]$KeywordsPath,
    [string]$OutPath,
    [string]$PythonExe
)

Set-StrictMode -Version 2.0
$ErrorActionPreference = 'Stop'

# Tracked files that never go to the server. Everything else that git tracks at HEAD is packed.
# (.env files, databases, uploads/ and output/ are not tracked; the bundle check refuses them too.)
$ExcludeFromBundle = @('tests/', 'docs/', 'CLAUDE.md')

function Get-FullPath([string]$Path) {
    return $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($Path)
}

# Run a program and stop the script if it fails. The exit code decides: npm and git also write
# warnings to stderr, which Windows PowerShell 5.1 would otherwise turn into errors.
function Invoke-Tool([string]$What, [string]$Exe, [string[]]$Arguments) {
    $previous = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try { & $Exe @Arguments } finally { $ErrorActionPreference = $previous }
    if ($LASTEXITCODE -ne 0) { throw "$What 失敗（結束代碼 $LASTEXITCODE）" }
}

$staging = $null
$failed = $false
try {
    [Console]::OutputEncoding = New-Object System.Text.UTF8Encoding $false
    $env:PYTHONUTF8 = '1'

    $root = Split-Path -Parent $PSScriptRoot
    $web = Join-Path $root 'web'
    $tools = Join-Path $PSScriptRoot 'bundle_tools.py'
    if (-not $OutPath) {
        $name = 'mir-bundle.tar.gz'
        if ($CodeOnly) { $name = 'mir-update.tar.gz' }
        $OutPath = Join-Path (Join-Path $root 'dist') $name
        # dist\ is not in git, so a fresh clone does not have it yet.
        New-Item -ItemType Directory -Path (Join-Path $root 'dist') -Force | Out-Null
    }
    if (-not $PythonExe) { $PythonExe = Join-Path $root '.venv\Scripts\python.exe' }
    $OutPath = Get-FullPath $OutPath
    $PythonExe = Get-FullPath $PythonExe
    $KeywordsPath = Get-FullPath $KeywordsPath
    if (-not $CodeOnly) { $DbPath = Get-FullPath $DbPath }

    if (-not (Test-Path -LiteralPath $PythonExe -PathType Leaf)) { throw "找不到 Python：$PythonExe（用 -PythonExe 指定）" }
    if (-not $CodeOnly -and -not (Test-Path -LiteralPath $DbPath -PathType Leaf)) { throw "找不到資料庫：$DbPath" }
    if (-not (Test-Path -LiteralPath $KeywordsPath -PathType Leaf)) { throw "找不到關鍵字清單：$KeywordsPath" }
    foreach ($name in 'git', 'npm.cmd') {
        if (-not (Get-Command $name -ErrorAction SilentlyContinue)) { throw "找不到指令：$name" }
    }

    # Checked before anything is deleted: a typo such as -OutPath .\mir.db must never remove a real file.
    $outArguments = @($tools, 'check-out', $OutPath, '--tracked-root', $root, '--input', $KeywordsPath)
    if (-not $CodeOnly) { $outArguments += @('--input', $DbPath) }
    Invoke-Tool '檢查 -OutPath' $PythonExe $outArguments

    # A bundle from an earlier run must not look like the result of this one.
    if (Test-Path -LiteralPath $OutPath) { Remove-Item -LiteralPath $OutPath -Force }

    # The bundle is the tracked files of HEAD plus a build of the working folder: both must be the same code.
    $changed = @(Invoke-Tool 'git status' 'git' @('-C', $root, 'status', '--porcelain', '--untracked-files=no'))
    $newWebFiles = @(Invoke-Tool 'git status（web）' 'git' @('-C', $root, 'status', '--porcelain', '--untracked-files=all', '--', 'web'))
    $dirty = @($changed + $newWebFiles | Where-Object { $_ } | Sort-Object -Unique)
    if ($dirty.Count -gt 0) {
        throw "有還沒 commit 的變更，打包內容會和 HEAD 不一樣。先 commit 或還原：`n$($dirty -join "`n")"
    }
    # Vite copies VITE_* values from web/.env* into the built JavaScript, which everyone can download.
    $webEnv = @(Get-ChildItem -LiteralPath $web -Force -File -Filter '.env*')
    if ($webEnv.Count -gt 0) { throw "web/ 裡有 .env 檔，它的內容可能被打進網頁。先移走再打包" }

    $commit = Invoke-Tool 'git rev-parse' 'git' @('-C', $root, 'rev-parse', 'HEAD')

    $staging = Join-Path ([System.IO.Path]::GetTempPath()) ('mir-bundle-' + [guid]::NewGuid().ToString('N'))
    New-Item -ItemType Directory -Path (Join-Path $staging 'files\web') -Force | Out-Null

    # The data files come first: a wrong database or workbook fails before the slow build.
    if ($CodeOnly) {
        Write-Host "[1/4] 只換程式：不放任何資料庫；做主題名稱檔和關鍵字 JSON"
    }
    else {
        Write-Host "[1/4] 複製資料庫（SQLite backup API）、升級複本、做 integrity_check，再做主題名稱檔和關鍵字 JSON：$DbPath"
        # --migrate upgrades a temporary copy only; -DbPath is never upgraded.
        Invoke-Tool '複製並升級資料庫' $PythonExe @($tools, 'copy-db', $DbPath, (Join-Path $staging 'files\data\mir.db'), '--migrate')
    }
    Invoke-Tool '主題名稱檔' $PythonExe @($tools, 'topic-names', $KeywordsPath,
        (Join-Path $staging 'files\data\topic_names.json'))
    # The scheduled run on the server needs the keywords themselves (no notes, no disabled topics).
    Invoke-Tool '關鍵字 JSON' $PythonExe @($tools, 'keywords-json', $KeywordsPath,
        (Join-Path $staging 'files\data\keywords.json'))

    Write-Host "[2/4] 建置前端（npm ci、npm run build）"
    Push-Location -LiteralPath $web
    try {
        Invoke-Tool 'npm ci' 'npm.cmd' @('ci', '--no-fund')
        Invoke-Tool 'npm run build' 'npm.cmd' @('run', 'build')
    }
    finally { Pop-Location }
    $dist = Join-Path $web 'dist'
    if (-not (Test-Path -LiteralPath (Join-Path $dist 'index.html'))) { throw "建置後沒有 web\dist\index.html" }

    Copy-Item -LiteralPath $dist -Destination (Join-Path $staging 'files\web') -Recurse

    $database = 'included (first launch only)'
    if ($CodeOnly) { $database = 'not included (update)' }
    $info = "commit: $commit`nbuilt_at_utc: $((Get-Date).ToUniversalTime().ToString('yyyy-MM-ddTHH:mm:ssZ'))`ndatabase: $database`n"
    [System.IO.File]::WriteAllText((Join-Path $staging 'files\BUNDLE_INFO.txt'), $info)

    Write-Host "[3/4] 打包"
    # autocrlf off: files go in exactly as stored in git (LF). umask 022: scripts 755, other files 644.
    $gitOptions = @('-C', $root, '-c', 'core.autocrlf=false', '-c', 'core.eol=lf', '-c', 'tar.umask=0022',
                    'archive', '--format=tar')
    # The working tree is clean (checked above), so these are the "git ls-files" files minus the list.
    $pathspecs = @('--', '.') + @($ExcludeFromBundle | ForEach-Object { ":(exclude)$_" })
    Invoke-Tool 'git archive' 'git' ($gitOptions + @('-o', (Join-Path $staging 'source.tar'), 'HEAD') + $pathspecs)
    Invoke-Tool 'git archive deploy' 'git' ($gitOptions + @('-o', (Join-Path $staging 'server.tar'), 'HEAD:deploy'))
    # Packed by Python, not by the Windows tar: that one crashes on non-ASCII file names.
    $built = Join-Path $staging 'mir-bundle.tar.gz'
    Invoke-Tool '打包' $PythonExe @($tools, 'pack', $built,
        '--archive', (Join-Path $staging 'source.tar'), '--archive', (Join-Path $staging 'server.tar'),
        '--folder', (Join-Path $staging 'files'))

    Write-Host "[4/4] 檢查打包檔"
    $checkArguments = @($tools, 'check', $built)
    if ($CodeOnly) { $checkArguments += '--code-only' }
    Invoke-Tool '打包檔檢查' $PythonExe $checkArguments

    Move-Item -LiteralPath $built -Destination $OutPath
    $size = [math]::Round((Get-Item -LiteralPath $OutPath).Length / 1MB, 2)
    Write-Host "完成：$OutPath（$size MB，commit $commit）"
    if ($CodeOnly) {
        Write-Host "這是更新用的打包檔：沒有資料庫，解壓不會蓋掉伺服器的資料庫。第一次安裝不能用它。"
    }
    else {
        Write-Host "注意：打包檔裡有報告資料庫，只給第一次安裝用。更新版本請改用 -CodeOnly。"
        Write-Host "只上傳到自己的伺服器，不要寄給別人，不要放上 GitHub。"
    }
}
catch {
    $failed = $true
    Write-Host "打包失敗：$($_.Exception.Message)" -ForegroundColor Red
}
finally {
    if ($staging -and (Test-Path -LiteralPath $staging)) {
        try { Remove-Item -LiteralPath $staging -Recurse -Force }
        catch {
            $failed = $true
            Write-Host "暫存資料夾刪不掉（裡面有資料庫複本），請手動刪除：$staging" -ForegroundColor Red
        }
    }
}
if ($failed) { exit 1 }
exit 0
