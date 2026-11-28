"""Prove that a deployment bundle works, on this computer, with fake data only.

  .venv\\Scripts\\python.exe scripts\\verify_deploy_bundle.py              (add --browser for the CSP check)

1. Seeds a temporary report database and a random account (tests/e2e_seed.py).
2. Runs make_deploy_bundle.ps1 (also checks that it fails loudly on bad input).
3. Unpacks the bundle into a new temporary folder, builds a new virtual environment there and
   installs requirements.txt (downloads from PyPI).
4. Writes .env from .env.server.example, starts the server from the unpacked folder on
   127.0.0.1:8100 and checks pages, assets, blocked paths, login, reports, live activity, logout.
5. Deletes every temporary folder.

No Claude or Tavily call. The real mir.db, .env and data/ are never read.
COOKIE_SECURE=false is used only because this local test is plain http.
Needs Windows (the bundle script is PowerShell). --browser also needs web/node_modules and the
Playwright Chromium download; it does not use the e2e ports.
"""

from __future__ import annotations

import argparse
import http.client
import json
import os
import shutil
import socket
import sqlite3
import subprocess
import sys
import tarfile
import tempfile
import time
from contextlib import closing
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "scripts"), str(ROOT / "tests"), str(ROOT / "src")]

import bundle_tools  # noqa: E402
import e2e_seed  # noqa: E402

HOST, PORT = "127.0.0.1", 8100
LONG_CACHE = "public, max-age=31536000, immutable"
BLOCKED = [
    "/.env", "/.env.server.example", "/data/mir.db", "/data/auth.db", "/auth.db", "/mir.db",
    "/data/backups/x.db", "/output/x", "/uploads/x", "/server.log", "/requirements.txt", "/BUNDLE_INFO.txt",
    "/src/mir/api/config.py", "/web/dist/index.html", "/index.html", "/run.sh",
    "/../.env", "/%2e%2e/.env", "/assets/.env", "/assets/../index.html", "/assets/..%2f..%2f..%2f.env",
    "/assets/%2e%2e%2f%2e%2e%2fdata%2fmir.db", "/assets/..%5c..%5c.env", "/reports/..%2f.env",
    "/reports/%2e%2e/data/auth.db", "/api/../.env", "/api/reports/..%2f..%2fdata%2fmir.db",
    "/docs", "/openapi.json",
]

checks = 0


def ok(condition: bool, what: str) -> None:
    global checks
    if not condition:
        raise AssertionError(what)
    checks += 1


def say(text: str) -> None:
    print(text, flush=True)


def request(method: str, path: str, *, cookie: str | None = None, body: dict | None = None):
    """The path goes on the wire exactly as written."""
    conn = http.client.HTTPConnection(HOST, PORT, timeout=15)
    try:
        headers = {"Cookie": cookie} if cookie else {}
        data = None
        if body is not None:
            data, headers["Content-Type"] = json.dumps(body).encode("utf-8"), "application/json"
        conn.request(method, path, body=data, headers=headers)
        r = conn.getresponse()
        return r.status, r.read(), {k.lower(): v for k, v in r.getheaders()}
    finally:
        conn.close()


def run_bundle_script(db_path: str, out: Path) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
         "-File", str(ROOT / "scripts" / "make_deploy_bundle.ps1"), "-DbPath", db_path, "-OutPath", str(out)],
        capture_output=True, stdin=subprocess.DEVNULL, text=True, encoding="utf-8", errors="replace",
        timeout=900)


def check_script_fails_loudly(work: Path, seed: dict) -> None:
    out = work / "must-not-exist.tar.gz"
    not_mir = work / "not-mir.db"
    with closing(sqlite3.connect(not_mir)) as con, con:
        con.execute("CREATE TABLE sessions (x)")
    for label, db_path in (("資料庫不存在", str(work / "nope.db")), ("不是 mir 的資料庫", str(not_mir))):
        done = run_bundle_script(db_path, out)
        ok(done.returncode == 1 and "打包失敗" in done.stdout, f"打包腳本應該失敗：{label}\n{done.stdout}")
        ok(not out.exists(), f"失敗後不能留下打包檔：{label}")
        say(f"  打包腳本遇到「{label}」：結束代碼 1，有訊息，沒有留下打包檔")
    stray = ROOT / "web" / "verify-stray-file.txt"
    stray.write_text("temporary\n", encoding="utf-8")
    try:
        done = run_bundle_script(seed["db"], out)
        ok(done.returncode == 1 and "還沒 commit" in done.stdout, f"有未 commit 的檔案時應該失敗\n{done.stdout}")
        say("  打包腳本遇到「web/ 有未 commit 的檔案」：結束代碼 1，有訊息")
    finally:
        stray.unlink()


LEFT_OUT = ("tests", "docs", "CLAUDE.md")       # not shipped: the server must work without them


def find_gnu_tar() -> Path | None:
    """The GNU tar that comes with Git for Windows, or one on PATH (the server uses GNU tar)."""
    candidates = []
    git = shutil.which("git")
    if git:
        candidates += [base / "usr" / "bin" / "tar.exe" for base in Path(git).resolve().parents]
    if shutil.which("tar"):
        candidates.append(Path(shutil.which("tar")))
    for tar in candidates:
        if tar.is_file():
            version = subprocess.run([str(tar), "--version"], capture_output=True, text=True, timeout=30)
            if "GNU tar" in version.stdout:
                return tar
    return None


def check_modes_names_and_line_endings(bundle: Path, unpacked: Path, work: Path) -> None:
    with tarfile.open(bundle) as tar:
        members = list(tar)
        shell = [m for m in members if m.name.endswith(".sh")]
        unix_text = [m for m in members if m.name.endswith((".sh", ".env.server.example"))]
        ok(not any("\\" in m.name for m in members), "打包檔的路徑有反斜線")
        ok({"run.sh", "post-restart.sh"} <= {m.name for m in shell}, "缺少 .sh")
        for member in shell:
            ok(member.mode == 0o755, f"{member.name} 權限是 {member.mode:o}")
            # the mode a Linux extraction with the safe "data" filter would set
            ok(tarfile.data_filter(member, str(unpacked)).mode == 0o755, f"{member.name} 解壓後權限")
        for member in unix_text:
            ok(b"\r" not in tar.extractfile(member).read(), f"{member.name} 有 CR")
        files = {m.name for m in members if m.isfile()}
    say(f"  路徑都用斜線；{'、'.join(sorted(m.name for m in shell))}：權限 755（data filter 解壓後也是 755）；"
        f"{len(unix_text)} 個伺服器檔案換行都是 LF")

    gnu = find_gnu_tar()
    if gnu is None:
        say("  注意：這台電腦沒有 GNU tar，沒有做 GNU tar 解壓測試")
        return
    target = work / "gnu"
    target.mkdir()
    env = os.environ | {"PATH": str(gnu.parent) + os.pathsep + os.environ.get("PATH", "")}

    def run_tar(*args: str) -> str:
        done = subprocess.run([str(gnu), "--force-local", *args], env=env, capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=120)
        ok(done.returncode == 0 and not done.stderr.strip(), f"GNU tar 失敗：{done.returncode} {done.stderr}")
        return done.stdout

    run_tar("-xzf", bundle.as_posix(), "-C", target.as_posix())
    extracted = {p.relative_to(target).as_posix() for p in target.rglob("*") if p.is_file()}
    ok(extracted == files, f"GNU tar 解出的檔案不一樣：{sorted(extracted ^ files)[:5]}")
    listing = {line.split()[-1]: line.split()[0] for line in run_tar("-tvzf", bundle.as_posix()).splitlines()}
    for member in shell:
        ok(listing[member.name] == "-rwxr-xr-x", f"GNU tar 看到的權限：{member.name} {listing[member.name]}")
    say(f"  GNU tar（Git for Windows 附的版本，不是在 Linux 上）解壓：沒有任何警告，{len(extracted)} 個檔案一致，"
        ".sh 顯示 -rwxr-xr-x")


def scan_bundle(bundle: Path, work: Path) -> None:
    report = bundle_tools.check_bundle(bundle)
    ok(report.problems == [], f"打包檔檢查有問題：{report.problems}")
    unpacked = work / "scan"
    with tarfile.open(bundle) as tar:
        tar.extractall(unpacked, filter="data")

    names = sorted(p.relative_to(unpacked).as_posix() for p in unpacked.rglob("*") if p.is_file())
    bad = {n: bundle_tools.forbidden_reason(n) for n in names if bundle_tools.forbidden_reason(n)}
    ok(bad == {}, f"解壓後有禁止的檔案：{bad}")
    env_files = [n for n in names if Path(n).name.startswith(".env")]
    databases = [n for n in names if bundle_tools.DATABASE_NAME.search(n)]
    ok(env_files == [".env.example", ".env.server.example", "deploy/.env.server.example"], f".env 檔：{env_files}")
    ok(databases == ["data/mir.db"], f"資料庫檔：{databases}")
    ok(not any(n.startswith(("uploads/", "output/", "data/backups/")) for n in names), "有 uploads/output/backups")
    ok(not any((unpacked / name).exists() for name in LEFT_OUT), "tests/、docs/ 或 CLAUDE.md 還在")
    ok((unpacked / "README.md").is_file() and (unpacked / ".env.example").is_file(), "缺 README.md 或 .env.example")
    say(f"  解壓後 {len(names)} 個檔案；tests/、docs/、CLAUDE.md 都不在；README.md、.env.example 在")
    say(f"  .env 只有範本（{'、'.join(env_files)}）；資料庫只有 data/mir.db（沒有 auth.db）；"
        "uploads/、output/、data/backups/ 都沒有")

    database = unpacked / "data" / "mir.db"
    everything = bundle_tools.scan_tree(unpacked)
    raw = bundle_tools.Scan()
    raw.add("data/mir.db（原始位元組）", database.read_bytes())
    values, tables = bundle_tools.scan_database(database)
    dist = bundle_tools.scan_tree(unpacked / "web" / "dist")
    ok(everything.items == len(names), "掃描的檔案數不對")
    ok(tables >= 2 and values.items > 0, "沒有掃到資料表內容")
    ok(dist.items >= 3, "web/dist 沒有掃到")
    areas = (
        (f"解壓後的全部檔案（{everything.items} 個）", everything),
        (f"data/mir.db 原始位元組（{database.stat().st_size} bytes）", raw),
        (f"data/mir.db 全部資料表的文字欄位（{tables} 個資料表加結構，{values.items} 個值）", values),
        (f"web/dist/ 全部檔案（{dist.items} 個）", dist),
    )
    say("  掃描結果（像 key 的字串 / 開頭字樣：允許、不允許）：")
    for label, scan in areas:
        allowed = sum(hit.allowed for hit in scan.literals)
        say(f"    {label}：像 key {len(scan.key_like)} / 允許 {allowed}、不允許 {len(scan.literals) - allowed}")
        ok(scan.key_like == [], f"{label} 有像 key 的字串：{scan.key_like}")
        ok(all(hit.allowed for hit in scan.literals), f"{label} 有不允許的開頭字樣：{scan.problems()}")
    say("  開頭字樣出現的全部位置：")
    for hit in everything.literals:
        say(f"    {hit.where} 第 {hit.line} 行（遮蔽規則，允許）")
    ok([(hit.where, hit.allowed) for hit in everything.literals] == [(bundle_tools.REDACTION_FILE, True)] * 2,
       f"開頭字樣應該只有 db.py 的兩行：{everything.literals}")
    ok(raw.literals == [] and values.literals == [] and dist.literals == [], "資料庫或 web/dist 有開頭字樣")
    check_modes_names_and_line_endings(bundle, unpacked, work)


def server_env(app_dir: Path) -> dict[str, str]:
    """Nothing from this computer's settings or keys reaches the test server."""
    drop = ("MIR_", "ANTHROPIC", "TAVILY", "COOKIE_SECURE", "DOCS_ENABLED", "TRUSTED_PROXIES",
            "DATABASE_URL", "PYTHONPATH", "VIRTUAL_ENV")
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith(drop)}
    return env | {"PYTHONPATH": str(app_dir / "src"), "PYTHONUTF8": "1", "PYTHONUNBUFFERED": "1"}


def write_env(app_dir: Path, seed: dict) -> None:
    fill = {"MIR_ADMIN_USERNAME": f"'{seed['username']}'", "MIR_ADMIN_PASSWORD_HASH": f"'{seed['password_hash']}'",
            "MIR_SESSION_PEPPER": f"'{seed['pepper']}'", "MIR_DB_PATH": "data/mir.db",
            "MIR_WEB_DIST": "web/dist", "COOKIE_SECURE": "false"}
    lines = (app_dir / ".env.server.example").read_text(encoding="utf-8").splitlines()
    for i, line in enumerate(lines):
        name = line.partition("=")[0]
        if name in fill:
            lines[i] = f"{name}={fill.pop(name)}"
    ok(not fill, f".env.server.example 少欄位：{list(fill)}")
    (app_dir / ".env").write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")


def wait_for_server(process: subprocess.Popen, log: Path) -> None:
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise AssertionError("伺服器停掉了：\n" + log.read_text(encoding="utf-8", errors="replace"))
        try:
            if request("GET", "/api/health")[0] == 200:
                return
        except OSError:
            time.sleep(0.3)
    raise AssertionError("60 秒內伺服器沒有回應")


def check_pages_and_assets(app_dir: Path) -> None:
    index = (app_dir / "web" / "dist" / "index.html").read_bytes()
    pages = ("/", "/login", "/activity", "/reports", "/reports/1", "/upload", "/curate", "/newsletter",
             "/settings")
    for path in pages:
        status, body, headers = request("GET", path)
        ok(status == 200 and body == index, f"{path} 應該回 index.html，得到 {status}")
        ok(headers["cache-control"] == "no-store", f"{path} 要 no-store")
        ok("default-src 'self'" in headers["content-security-policy"], f"{path} 要有 CSP")
    ok(b"<script>" not in index and b"<style" not in index, "index.html 有行內 script 或 style")
    say(f"  {len(pages)} 個頁面網址（含 / 和 /reports/1）回 index.html：no-store、有 CSP、沒有行內 script")
    assets = sorted((app_dir / "web" / "dist" / "assets").iterdir())
    for asset in assets:
        status, body, headers = request("GET", f"/assets/{asset.name}")
        ok(status == 200 and body == asset.read_bytes(), f"/assets/{asset.name} 得到 {status}")
        if asset.suffix in (".js", ".css"):
            ok(headers["cache-control"] == LONG_CACHE, f"{asset.name} 要長期快取")
            expected = "text/javascript" if asset.suffix == ".js" else "text/css"
            ok(headers["content-type"].startswith(expected), f"{asset.name} content-type {headers['content-type']}")
        say(f"  /assets/{asset.name}：200，{headers['content-type']}，{headers['cache-control']}")


def check_blocked(cookie: str | None) -> None:
    secrets_on_disk = (b"MIR_SESSION_PEPPER", b"SQLite format 3", b"scrypt$")
    for path in BLOCKED:
        status, body, _headers = request("GET", path, cookie=cookie)
        ok(status == 404, f"{path} 應該是 404，得到 {status}")
        ok(not any(s in body for s in secrets_on_disk), f"{path} 回應含機密內容")
    who = "登入後" if cookie else "未登入"
    say(f"  {who}：{len(BLOCKED)} 個禁止路徑全部 404（/.env、/data/mir.db、/data/auth.db、穿越寫法、/docs 等）")


def read_one_event(cookie: str, app_dir: Path, python: Path) -> int:
    """Open the live stream, let another process write a row with log_activity(), receive it."""
    conn = http.client.HTTPConnection(HOST, PORT, timeout=20)
    try:
        conn.request("GET", "/api/activity/stream", headers={"Cookie": cookie})
        response = conn.getresponse()
        ok(response.status == 200 and response.getheader("content-type", "").startswith("text/event-stream"),
           f"SSE 開啟失敗 {response.status}")
        ok(response.readline().startswith(b"retry:"), "SSE 第一行")
        code = ("from mir import db; e = db.get_engine('sqlite:///data/mir.db'); "
                "print(db.log_activity('verify_deploy', source='verify', reason='SSE check', engine=e))")
        written = subprocess.run([str(python), "-c", code], cwd=app_dir, env=server_env(app_dir),
                                 capture_output=True, text=True, timeout=60, check=True)
        row_id = int(written.stdout.split()[-1])
        began = time.monotonic()
        event_id = None
        while time.monotonic() - began < 15:
            line = response.readline().decode("utf-8").rstrip("\n")
            if line.startswith("id: "):
                event_id = int(line[4:])
            elif line.startswith("data: ") and event_id == row_id:
                data = json.loads(line[6:])
                ok(data["step"] == "verify_deploy" and data["id"] == row_id, "SSE 內容不對")
                return row_id
        raise AssertionError("15 秒內沒有收到 SSE 事件")
    finally:
        conn.close()


def check_login_flow(seed: dict, app_dir: Path, python: Path) -> None:
    for path in ("/api/reports", "/api/reports/1", "/api/activity", "/api/activity/stream", "/api/auth/me"):
        ok(request("GET", path)[0] == 401, f"未登入 {path} 應該 401")
    say("  未登入：資料 API 全部 401")
    credentials = {"username": seed["username"], "password": seed["password"]}
    status, _b, _h = request("POST", "/api/auth/login", body=credentials | {"password": seed["password"] + "x"})
    ok(status == 401, "錯密碼應該 401")
    status, _b, headers = request("POST", "/api/auth/login", body=credentials)
    ok(status == 204, f"登入失敗 {status}")
    set_cookie = headers["set-cookie"].lower()
    ok("httponly" in set_cookie and "samesite=strict" in set_cookie, "cookie 屬性")
    cookie = headers["set-cookie"].split(";")[0]
    say("  登入：錯密碼 401；正確 204，cookie 是 HttpOnly、SameSite=Strict")
    status, body, _h = request("GET", "/api/reports", cookie=cookie)
    listing = json.loads(body)
    ok(status == 200 and listing["total"] > 0, "報告清單")
    report_id = listing["items"][-1]["id"]
    status, body, _h = request("GET", f"/api/reports/{report_id}", cookie=cookie)
    detail = json.loads(body)
    ok(status == 200 and detail["id"] == report_id and "extracted_text" not in detail, "報告詳細")
    say(f"  報告清單：200，{listing['total']} 篇；報告詳細 #{report_id}：200，沒有全文欄位")
    row_id = read_one_event(cookie, app_dir, python)
    say(f"  即時動態（SSE）：另一個程序用 log_activity() 寫入第 {row_id} 筆，串流收到同一筆")
    check_blocked(cookie)
    ok(request("POST", "/api/auth/logout", cookie=cookie, body={})[0] == 204, "登出")
    ok(request("GET", "/api/reports", cookie=cookie)[0] == 401, "登出後舊 cookie 應該 401")
    say("  登出：204；之後用舊 cookie 讀報告：401")


def browser_check(seed: dict) -> None:
    done = subprocess.run(["node", str(ROOT / "scripts" / "verify_csp_browser.mjs"), f"http://{HOST}:{PORT}"],
                          env=os.environ | {"VERIFY_USER": seed["username"], "VERIFY_PASSWORD": seed["password"]},
                          capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180)
    say(done.stdout.rstrip())
    ok(done.returncode == 0, f"瀏覽器檢查失敗：\n{done.stderr}")


def verify(work: Path, seed: dict, bundle: Path | None, browser: bool) -> None:
    if bundle is None:
        say("[1] 打包腳本：錯誤情況")
        check_script_fails_loudly(work, seed)
        say("[2] 打包（暫存假資料庫）")
        bundle = work / "mir-bundle.tar.gz"
        done = run_bundle_script(seed["db"], bundle)
        ok(done.returncode == 0 and bundle.is_file(), f"打包失敗：\n{done.stdout}\n{done.stderr}")
        for line in done.stdout.splitlines():
            if "integrity_check" in line or line.startswith("完成"):
                say("  " + line)
    say("[3] 解壓後掃描，檢查權限和換行")
    scan_bundle(bundle, work)

    say("[4] 解壓到新的暫存資料夾，建立全新虛擬環境，安裝 requirements.txt")
    app_dir = work / "server" / "mir"
    app_dir.mkdir(parents=True)
    with tarfile.open(bundle) as tar:
        tar.extractall(app_dir, filter="data")
    for name in ("run.sh", "post-restart.sh"):
        ok(b"\r" not in (app_dir / name).read_bytes(), f"{name} 有 CR")
    subprocess.run([sys.executable, "-m", "venv", str(app_dir / ".venv")], check=True, timeout=300)
    python = app_dir / ".venv" / "Scripts" / "python.exe"
    if not python.exists():
        python = app_dir / ".venv" / "bin" / "python"
    subprocess.run([str(python), "-m", "pip", "install", "--quiet", "--disable-pip-version-check",
                    "-r", "requirements.txt"], cwd=app_dir, env=server_env(app_dir), check=True, timeout=900)
    say("  run.sh、post-restart.sh 換行是 LF；pip install 完成")

    say(f"[5] 啟動伺服器（{HOST}:{PORT}，正式模式；本機 http 測試所以 COOKIE_SECURE=false）")
    ok(not any((app_dir / name).exists() for name in LEFT_OUT), "伺服器資料夾裡不該有 tests/、docs/、CLAUDE.md")
    say("  伺服器資料夾裡沒有 tests/、docs/、CLAUDE.md")
    write_env(app_dir, seed)
    log = app_dir / "server.log"
    with socket.socket() as probe:
        ok(probe.connect_ex((HOST, PORT)) != 0, f"連接埠 {PORT} 已經被占用")
    with log.open("wb") as handle:
        process = subprocess.Popen([str(python), "-m", "mir", "api", "--host", HOST, "--port", str(PORT)],
                                   cwd=app_dir, env=server_env(app_dir), stdout=handle, stderr=subprocess.STDOUT)
    try:
        wait_for_server(process, log)
        started = log.read_text(encoding="utf-8", errors="replace")
        ok(str((app_dir / "data" / "mir.db").resolve()) in started and "前端：" in started,
           "伺服器用的不是解壓資料夾：\n" + started)
        say("  伺服器啟動（讀解壓資料夾裡的資料庫和前端）；環境裡沒有任何 Claude、Tavily key")
        check_pages_and_assets(app_dir)
        check_blocked(None)
        check_login_flow(seed, app_dir, python)
        if browser:
            say("[6] 用真的瀏覽器（Chromium）在 CSP 下操作一次")
            browser_check(seed)
    finally:
        process.terminate()
        try:
            process.wait(timeout=15)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=15)
    text = log.read_text(encoding="utf-8", errors="replace")
    ok(not any(s in text for s in (seed["password"], seed["pepper"], seed["password_hash"])), "server.log 含機密")
    ok("Traceback" not in text, "server.log 有錯誤堆疊：\n" + text)
    say("  server.log 沒有密碼、pepper、雜湊，沒有錯誤堆疊")


def remove_folder(folder: Path) -> bool:
    for _ in range(10):                      # Windows releases the files of a stopped process slowly
        shutil.rmtree(folder, ignore_errors=True)
        if not folder.exists():
            return True
        time.sleep(1)
    say(f"注意：暫存資料夾刪不掉，請手動刪除：{folder}")
    return False


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="verify a deployment bundle with fake data")
    parser.add_argument("--bundle", type=Path, help="check an existing bundle (its data/mir.db must be fake data)")
    parser.add_argument("--browser", action="store_true", help="also use the pages in headless Chromium")
    args = parser.parse_args()
    work = Path(tempfile.mkdtemp(prefix="mir-verify-")).resolve()
    seed = None
    code = 0
    try:
        seed = e2e_seed.create()
        verify(work, seed, args.bundle.resolve() if args.bundle else None, args.browser)
        say(f"結果：全部通過（{checks} 項檢查）")
    except Exception as exc:
        print(f"結果：失敗（已通過 {checks} 項）：{type(exc).__name__}: {exc}", file=sys.stderr)
        code = 1
    finally:
        folders = [work] + ([Path(seed["dir"])] if seed else [])
        if all([remove_folder(f) for f in folders]):
            say("暫存資料夾已刪除")
        else:
            code = 1
    return code


if __name__ == "__main__":
    raise SystemExit(main())
