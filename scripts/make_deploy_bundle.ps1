<#
.SYNOPSIS
  Build mir-bundle.tar.gz, the files to upload to the server.

.DESCRIPTION
  Contents: every file tracked by git at HEAD, the files of deploy/ again at the bundle root
  (run.sh, post-restart.sh, .env.server.example), a freshly built web/dist/, and a copy of one
  report database as data/mir.db (SQLite backup API, then PRAGMA integrity_check = ok).
  .env, login databases, other databases, uploads/, output/ and data/backups/ never go in; the
  finished file is checked and the script fails if one does. Works in Windows PowerShell 5.1.

.PARAMETER DbPath
  The report database to ship. Required on purpose: there is no default. On the user's PC the real
  database is mir.db in the project root.

.PARAMETER OutPath
  Where to write the bundle. Default: dist\mir-bundle.tar.gz in the project (dist/ is not in git).

.PARAMETER PythonExe
  Python used for the database copy and the checks. Default: .venv\Scripts\python.exe in the project.

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File scripts\make_deploy_bundle.ps1 -DbPath .\mir.db
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)][string]$DbPath,
    [string]$OutPath,
    [string]$PythonExe
)

Set-StrictMode -Version 2.0
$ErrorActionPreference = 'Stop'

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
    if (-not $OutPath) { $OutPath = Join-Path $root 'dist\mir-bundle.tar.gz' }
    if (-not $PythonExe) { $PythonExe = Join-Path $root '.venv\Scripts\python.exe' }
    $OutPath = Get-FullPath $OutPath
    $PythonExe = Get-FullPath $PythonExe
    $DbPath = Get-FullPath $DbPath

    # The Windows tar (bsdtar). A GNU tar earlier in PATH (Git Bash) behaves differently.
    $tar = Join-Path $env:SystemRoot 'System32\tar.exe'
    if (-not (Test-Path -LiteralPath $tar -PathType Leaf)) { throw "找不到 Windows 內建的 tar：$tar" }
    if (-not (Test-Path -LiteralPath $PythonExe -PathType Leaf)) { throw "找不到 Python：$PythonExe（用 -PythonExe 指定）" }
    if (-not (Test-Path -LiteralPath $DbPath -PathType Leaf)) { throw "找不到資料庫：$DbPath" }
    foreach ($name in 'git', 'npm.cmd') {
        if (-not (Get-Command $name -ErrorAction SilentlyContinue)) { throw "找不到指令：$name" }
    }

    # A bundle from an earlier run must not look like the result of this one.
    if (Test-Path -LiteralPath $OutPath) { Remove-Item -LiteralPath $OutPath -Force }

    # The bundle is "git archive HEAD" plus a build of the working folder: both must be the same code.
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

    Write-Host "[1/4] 建置前端（npm ci、npm run build）"
    Push-Location -LiteralPath $web
    try {
        Invoke-Tool 'npm ci' 'npm.cmd' @('ci', '--no-fund')
        Invoke-Tool 'npm run build' 'npm.cmd' @('run', 'build')
    }
    finally { Pop-Location }
    $dist = Join-Path $web 'dist'
    if (-not (Test-Path -LiteralPath (Join-Path $dist 'index.html'))) { throw "建置後沒有 web\dist\index.html" }

    $staging = Join-Path ([System.IO.Path]::GetTempPath()) ('mir-bundle-' + [guid]::NewGuid().ToString('N'))
    New-Item -ItemType Directory -Path (Join-Path $staging 'files\web') -Force | Out-Null
    Copy-Item -LiteralPath $dist -Destination (Join-Path $staging 'files\web') -Recurse

    Write-Host "[2/4] 複製資料庫（SQLite backup API，再做 integrity_check）：$DbPath"
    Invoke-Tool '複製資料庫' $PythonExe @($tools, 'copy-db', $DbPath, (Join-Path $staging 'files\data\mir.db'))
    $info = "commit: $commit`nbuilt_at_utc: $((Get-Date).ToUniversalTime().ToString('yyyy-MM-ddTHH:mm:ssZ'))`n"
    [System.IO.File]::WriteAllText((Join-Path $staging 'files\BUNDLE_INFO.txt'), $info)

    Write-Host "[3/4] 打包"
    # autocrlf off: files go in exactly as stored in git (LF). umask 022: scripts 755, other files 644.
    $gitOptions = @('-C', $root, '-c', 'core.autocrlf=false', '-c', 'core.eol=lf', '-c', 'tar.umask=0022',
                    'archive', '--format=tar')
    Invoke-Tool 'git archive' 'git' ($gitOptions + @('-o', (Join-Path $staging 'source.tar'), 'HEAD'))
    Invoke-Tool 'git archive deploy' 'git' ($gitOptions + @('-o', (Join-Path $staging 'server.tar'), 'HEAD:deploy'))
    # "@file.tar" makes bsdtar copy the entries of that archive, with the file modes git recorded.
    Push-Location -LiteralPath $staging
    try {
        Invoke-Tool 'tar（打包）' $tar @('-czf', 'mir-bundle.tar.gz', '@source.tar', '@server.tar',
                                      '-C', 'files', 'web', 'data', 'BUNDLE_INFO.txt')
    }
    finally { Pop-Location }
    $built = Join-Path $staging 'mir-bundle.tar.gz'

    Write-Host "[4/4] 檢查打包檔"
    Invoke-Tool '打包檔檢查' $PythonExe @($tools, 'check', $built)

    $outFolder = Split-Path -Parent $OutPath
    if (-not (Test-Path -LiteralPath $outFolder)) { New-Item -ItemType Directory -Path $outFolder -Force | Out-Null }
    Move-Item -LiteralPath $built -Destination $OutPath
    $size = [math]::Round((Get-Item -LiteralPath $OutPath).Length / 1MB, 2)
    Write-Host "完成：$OutPath（$size MB，commit $commit）"
    Write-Host "注意：打包檔裡有報告資料庫。只上傳到自己的伺服器，不要寄給別人，不要放上 GitHub。"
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
