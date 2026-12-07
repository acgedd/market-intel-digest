"""Prove that a deployment bundle works, on this computer, with fake data only.

  .venv\\Scripts\\python.exe scripts\\verify_deploy_bundle.py              (add --browser for the CSP check)

1. Seeds a temporary report database and a random account (tests/e2e_seed.py), takes the s21 tables
   out of it (an old database: the bundle's copy must come out upgraded, this one unchanged), and makes
   a keyword workbook full of marker strings (tests/marker_workbook.py).
2. Runs make_deploy_bundle.ps1 (also checks that it fails loudly on bad input, that a wrong -OutPath
   deletes nothing, and that it never changes the database it is given). The "uncommitted change"
   cases run in a temporary clone: no file of this project is edited. At the end it also builds an
   update bundle (-CodeOnly) and updates the installation with it: the server's database must stay.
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
import contextlib
import hashlib
import http.client
import io
import json
import os
import re
import secrets
import shutil
import socket
import sqlite3
import stat
import subprocess
import sys
import tarfile
import tempfile
import time
import zipfile
from contextlib import closing
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "scripts"), str(ROOT / "tests"), str(ROOT / "src")]

import bundle_tools  # noqa: E402
import e2e_seed  # noqa: E402
from marker_workbook import make_marker_workbook  # noqa: E402
from mir import keywords  # noqa: E402
from mir.api import database as bundle_database  # noqa: E402

HOST, PORT = "127.0.0.1", 8100
# What the dashboard page sends with a request that changes something (the API's origin check).
BROWSER_LIKE = {"X-MIR-Request": "1", "Origin": f"http://{HOST}:{PORT}"}
VERIFY_TOPICS = {"MT-08": "驗證主題甲", "MT-01": "驗證主題乙", "TE-01": "驗證主題丙"}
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


def request(method: str, path: str, *, cookie: str | None = None, body: dict | None = None,
            extra: dict | None = None):
    """The path goes on the wire exactly as written."""
    conn = http.client.HTTPConnection(HOST, PORT, timeout=15)
    try:
        headers = ({"Cookie": cookie} if cookie else {}) | (extra or {})
        data = None
        if body is not None:
            data, headers["Content-Type"] = json.dumps(body).encode("utf-8"), "application/json"
        conn.request(method, path, body=data, headers=headers)
        r = conn.getresponse()
        return r.status, r.read(), {k.lower(): v for k, v in r.getheaders()}
    finally:
        conn.close()


def run_bundle_script(out: Path, *arguments: str, root: Path = ROOT) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
         "-File", str(root / "scripts" / "make_deploy_bundle.ps1"), *arguments, "-OutPath", str(out)],
        capture_output=True, stdin=subprocess.DEVNULL, text=True, encoding="utf-8", errors="replace",
        timeout=900)


def check_out_path_never_deletes(work: Path, seed: dict) -> None:
    """A wrong -OutPath must stop the script before it removes anything. Only copies in the work folder."""
    folder = work / "out-path"
    folder.mkdir()

    def copy_of(source: str, name: str) -> Path:
        return Path(shutil.copy2(source, folder / name))

    database = copy_of(seed["db"], "report-copy.db")
    keywords = copy_of(seed["keywords"], "keywords-copy.xlsx")
    named_db = copy_of(seed["db"], "database-named.tar.gz")
    named_words = copy_of(seed["keywords"], "keywords-named.tar.gz")
    notes = folder / "notes.txt"
    notes.write_text("keep me\n", encoding="utf-8")
    cases = [
        ("-OutPath 就是 -DbPath", database, database, keywords),
        ("-OutPath 就是 -KeywordsPath", keywords, database, keywords),
        ("-OutPath 就是 -DbPath（資料庫取名成 .tar.gz）", named_db, named_db, keywords),
        ("-OutPath 就是 -KeywordsPath（清單取名成 .tar.gz）", named_words, database, named_words),
        ("-OutPath 副檔名不是 .tar.gz", notes, database, keywords),
        ("-OutPath 的資料夾不存在", folder / "no-such-folder" / "x.tar.gz", database, keywords),
    ]
    for label, out, db_path, words_path in cases:
        files = sorted({p for p in (out, db_path, words_path) if p.is_file()})
        before = {p: fingerprint(p) for p in files}
        done = run_bundle_script(out, "-DbPath", str(db_path), "-KeywordsPath", str(words_path))
        output = done.stdout + done.stderr
        ok(done.returncode != 0 and "打包失敗" in output and "-OutPath" in output,
           f"打包腳本應該拒絕：{label}\n{output}")
        ok(all(p.is_file() and fingerprint(p) == before[p] for p in files), f"輸入檔被改到或刪掉：{label}")
        say(f"  打包腳本遇到「{label}」：結束代碼 {done.returncode}，{len(files)} 個既有檔案都在，SHA-256 沒變")
    ok(not (folder / "no-such-folder").exists(), "打包腳本不該建立 -OutPath 的資料夾")


def check_uncommitted_changes_fail(work: Path, seed: dict) -> None:
    """In a temporary clone: the working folder of this project is never edited."""
    clone = work / "clone"
    subprocess.run(["git", "clone", "--quiet", "--no-hardlinks", str(ROOT), str(clone)], check=True,
                   capture_output=True, timeout=600)

    def head(folder: Path) -> str:
        return subprocess.run(["git", "-C", str(folder), "rev-parse", "HEAD"], check=True, capture_output=True,
                              text=True, timeout=60).stdout.strip()

    ok(head(clone) == head(ROOT), "複本的 HEAD 和這裡不一樣")
    arguments = ("-DbPath", seed["db"], "-KeywordsPath", seed["keywords"], "-PythonExe", sys.executable)

    def must_stop(label: str, path: Path, content: bytes) -> None:
        original = path.read_bytes() if path.exists() else None
        path.write_bytes((original or b"") + content)
        out = work / "must-not-exist.tar.gz"
        done = run_bundle_script(out, *arguments, root=clone)
        output = done.stdout + done.stderr
        ok(done.returncode != 0 and "還沒 commit" in output and path.name in output,
           f"打包腳本應該停下來：{label}\n{output}")
        ok(not out.exists(), f"失敗後不能留下打包檔：{label}")
        if original is None:
            path.unlink()
        else:
            path.write_bytes(original)
        say(f"  打包腳本遇到「{label}」（暫存複本裡）：結束代碼 {done.returncode}，有訊息，沒有留下打包檔")

    must_stop("web/ 有未 commit 的檔案", clone / "web" / "verify-stray-file.txt", b"temporary\n")
    must_stop("已追蹤的檔案有未 commit 的變更", clone / "README.md", b"temporary change\n")


def check_script_fails_loudly(work: Path, seed: dict) -> None:
    out = work / "must-not-exist.tar.gz"
    not_mir = work / "not-mir.db"
    with closing(sqlite3.connect(not_mir)) as con, con:
        con.execute("CREATE TABLE sessions (x)")
    broken = work / "broken.xlsx"
    broken.write_bytes(b"not a workbook")
    database, words = ("-DbPath", seed["db"]), ("-KeywordsPath", seed["keywords"])

    def must_fail(label: str, arguments: tuple[str, ...], message: str) -> None:
        done = run_bundle_script(out, *arguments)
        output = done.stdout + done.stderr
        ok(done.returncode != 0 and message in output, f"打包腳本應該失敗：{label}\n{output}")
        ok(not out.exists(), f"失敗後不能留下打包檔：{label}")
        say(f"  打包腳本遇到「{label}」：結束代碼 {done.returncode}，有訊息，沒有留下打包檔")

    must_fail("資料庫不存在", ("-DbPath", str(work / "nope.db"), *words), "打包失敗")
    must_fail("不是 mir 的資料庫", ("-DbPath", str(not_mir), *words), "打包失敗")
    must_fail("關鍵字清單不存在", (*database, "-KeywordsPath", str(work / "nope.xlsx")), "打包失敗")
    must_fail("關鍵字清單是壞檔", (*database, "-KeywordsPath", str(broken)), "打包失敗")
    stuck = Path(shutil.copy2(seed["db"], work / "cannot-upgrade.db"))
    with closing(sqlite3.connect(stuck)) as con, con:
        con.execute("CREATE INDEX report_curation ON reports(url)")      # the new table cannot be created
    before = fingerprint(stuck)
    must_fail("資料庫複本升級失敗（migrate）", ("-DbPath", str(stuck), *words), "升級失敗")
    ok(fingerprint(stuck) == before and not list(work.glob("*.before-migrate-*")),
       "升級失敗時改到了 -DbPath 或它的資料夾")
    # PowerShell itself refuses these three, before the script runs
    must_fail("沒給 -KeywordsPath", database, "KeywordsPath")
    must_fail("沒給 -DbPath 也沒給 -CodeOnly", words, "DbPath")
    must_fail("-CodeOnly 又給 -DbPath", ("-CodeOnly", *database, *words), "Parameter")
    check_out_path_never_deletes(work, seed)
    check_uncommitted_changes_fail(work, seed)


def fingerprint(path: Path) -> tuple[str, int]:
    return hashlib.sha256(path.read_bytes()).hexdigest(), path.stat().st_mtime_ns


CURATION_TABLES = ("curation_history", "report_curation")


def curation_tables(database: Path) -> list[str]:
    with closing(sqlite3.connect(f"{database.resolve().as_uri()}?mode=ro", uri=True)) as con:
        names = {row[0] for row in con.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    return sorted(names & set(CURATION_TABLES))


def make_old_schema(database: Path) -> None:
    """The structure from before s21: without the two curation tables."""
    with closing(sqlite3.connect(database)) as con, con:
        for table in CURATION_TABLES:
            con.execute(f"DROP TABLE {table}")
    ok(curation_tables(database) == [], "假資料庫沒有變成舊結構")


def build_bundle(out: Path, *arguments: str) -> None:
    done = run_bundle_script(out, *arguments)
    ok(done.returncode == 0 and out.is_file(), f"打包失敗：\n{done.stdout}\n{done.stderr}")
    for line in done.stdout.splitlines():
        if "integrity_check" in line or line.startswith(("主題名稱檔完成", "關鍵字 JSON 完成", "完成")):
            say("  " + line)


LEFT_OUT = ("tests", "docs", "CLAUDE.md")       # not shipped: the server must work without them


def git_items(*arguments: str) -> list[str]:
    """Output of a git command run with -z."""
    done = subprocess.run(["git", "-C", str(ROOT), *arguments], capture_output=True, check=True, timeout=120)
    return [item for item in done.stdout.decode("utf-8").split("\0") if item]


def script_exclusions() -> list[str]:
    text = (ROOT / "scripts" / "make_deploy_bundle.ps1").read_text(encoding="utf-8-sig")
    found = re.search(r"^\$ExcludeFromBundle = @\(([^)]*)\)", text, re.MULTILINE)
    ok(found is not None, "打包腳本裡找不到 $ExcludeFromBundle")
    return re.findall(r"'([^']+)'", found.group(1))


def check_against_git(bundle: Path, names: list[str], code_only: bool) -> None:
    """The bundle is exactly: git ls-files minus the script's list, plus the files the script adds."""
    excluded = script_exclusions()
    ok(excluded == ["tests/", "docs/", "CLAUDE.md"], f"排除清單：{excluded}")
    tracked = git_items("ls-files", "-z")

    def matches(name: str, entry: str) -> bool:
        return name.startswith(entry) if entry.endswith("/") else name == entry

    left_out = [n for n in tracked if any(matches(n, e) for e in excluded)]
    expected = set(tracked) - set(left_out)
    expected |= {n.removeprefix("deploy/") for n in tracked if n.startswith("deploy/")}
    expected |= {"BUNDLE_INFO.txt", "data/topic_names.json", "data/keywords.json"}
    expected |= set() if code_only else {"data/mir.db"}
    dist = ROOT / "web" / "dist"
    expected |= {p.relative_to(ROOT).as_posix() for p in dist.rglob("*") if p.is_file()}
    ok(set(names) == expected, f"打包內容和 git ls-files 對不起來：{sorted(set(names) ^ expected)[:10]}")
    with tarfile.open(bundle) as tar:
        entries = [m.name.rstrip("/") for m in tar]              # folders too
    ok(not any(n == k or n.startswith(k + "/") for n in entries for k in LEFT_OUT),
       "打包檔裡有 tests、docs 或 CLAUDE.md 的項目")
    ok(not any(n.rsplit("/", 1)[-1] == "CLAUDE.md" for n in entries), "打包檔裡有 CLAUDE.md")
    counts = "、".join(f"{e} {sum(matches(n, e) for n in left_out)} 個" for e in excluded)
    say(f"  內容 = git ls-files（{len(tracked)} 個）扣掉腳本清單（{counts}），"
        "加上 deploy/ 複本、web/dist、打包時產生的檔案；一個不多一個不少")
    check_plain_archive()


def check_plain_archive() -> None:
    """GitHub's "Download ZIP" is a plain git archive: the exclusions must not apply to it."""
    plain = subprocess.run(["git", "-C", str(ROOT), "archive", "--format=tar", "HEAD"], capture_output=True,
                           check=True, timeout=300).stdout
    with tarfile.open(fileobj=io.BytesIO(plain)) as tar:
        complete = {m.name for m in tar if not m.isdir()}
    in_head = set(git_items("ls-tree", "-r", "-z", "--name-only", "HEAD"))
    ok(complete == in_head, f"git archive HEAD 少了檔案：{sorted(in_head - complete)[:10]}")
    # CLAUDE.md is a local-only file (not in Git); tests/ and docs/ must be in the plain archive.
    kept = {k: sum(n == k or n.startswith(k + "/") for n in complete) for k in ("tests", "docs")}
    ok(all(kept.values()), f"git archive HEAD 裡缺 tests/ 或 docs/：{kept}")
    say(f"  不加排除清單的 git archive HEAD：{len(complete)} 個檔案，和 HEAD 一樣多；"
        f"tests/ {kept['tests']} 個、docs/ {kept['docs']} 個")


def check_topic_names(unpacked: Path, names: list[str], seed: dict) -> None:
    entries = json.loads((unpacked / "data" / "topic_names.json").read_text(encoding="utf-8"))
    ok(all(set(e) == {"id", "name_zh"} for e in entries), "主題名稱檔有多的欄位")
    ok({e["id"]: e["name_zh"] for e in entries} == VERIFY_TOPICS, f"主題名稱檔內容：{entries}")
    marker = seed["marker"].encode()
    # data/keywords.json carries the keywords, categories and rules on purpose; the checks below cover it
    hits = [n for n in names if n != "data/keywords.json" and marker in (unpacked / n).read_bytes().upper()]
    ok(hits == [], f"關鍵字清單的其他內容出現在打包檔：{hits}")
    ok(not any(n.lower().endswith(".xlsx") for n in names), "打包檔裡有 Excel")
    say(f"  data/topic_names.json：{len(entries)} 個主題，每個只有 id、name_zh；假 Excel 其他欄位的標記字串"
        f"在解壓後 {len(names) - 1} 個檔案（不含 data/keywords.json）裡出現 0 次；沒有任何 .xlsx")
    check_keywords_json(unpacked, seed)


def check_keywords_json(unpacked: Path, seed: dict) -> None:
    """The scheduled run reads this file on the server: it must load, hold the enabled topics, and carry
    neither the notes nor the disabled topic nor a column the loader does not know."""
    path = unpacked / "data" / "keywords.json"
    text = path.read_text(encoding="utf-8")
    config = keywords.load_keyword_json(path)
    ok({t.id: t.topic_zh for t in config.topics} == VERIFY_TOPICS, "keywords.json 的主題不對")
    ok(all(t.note == "" for t in config.topics), "keywords.json 有備註")
    marker = seed["marker"]
    ok(f"{marker}-ID" not in text.upper() and "停用主題" not in text, "keywords.json 有停用的主題")
    ok(len(config.product_lines) == 1 and len(config.exclusions) == 1 and len(config.query_rules) == 5,
       "keywords.json 的產品線、排除規則或查詢規則數量不對")
    ok(config.disabled_count == 1, "keywords.json 的停用主題數不對")
    say(f"  data/keywords.json：{len(config.topics)} 個啟用主題、備註全是空字串、沒有停用的主題、"
        f"{len(config.query_rules)} 條查詢規則；讀得回來")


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


def check_modes_names_and_line_endings(bundle: Path, unpacked: Path, target: Path) -> None:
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


def scan_bundle(bundle: Path, work: Path, seed: dict, *, code_only: bool = False) -> None:
    report = bundle_tools.check_bundle(bundle, code_only=code_only)
    ok(report.problems == [], f"打包檔檢查有問題：{report.problems}")
    kind = "update" if code_only else "first"
    unpacked = work / f"scan-{kind}"
    with tarfile.open(bundle) as tar:
        tar.extractall(unpacked, filter="data")

    names = sorted(p.relative_to(unpacked).as_posix() for p in unpacked.rglob("*") if p.is_file())
    reasons = {n: bundle_tools.forbidden_reason(n, code_only=code_only) for n in names}
    bad = {n: reason for n, reason in reasons.items() if reason}
    ok(bad == {}, f"解壓後有禁止的檔案：{bad}")
    env_files = [n for n in names if Path(n).name.startswith(".env")]
    databases = [n for n in names if bundle_tools.DATABASE_NAME.search(n)]
    ok(env_files == [".env.example", ".env.server.example", "deploy/.env.server.example"], f".env 檔：{env_files}")
    ok(databases == ([] if code_only else ["data/mir.db"]), f"資料庫檔：{databases}")
    ok(not any(n.startswith(("uploads/", "output/", "data/backups/")) for n in names), "有 uploads/output/backups")
    ok(not any((unpacked / name).exists() for name in LEFT_OUT), "tests/、docs/ 或 CLAUDE.md 還在")
    ok((unpacked / "README.md").is_file() and (unpacked / ".env.example").is_file(), "缺 README.md 或 .env.example")
    say(f"  解壓後 {len(names)} 個檔案；tests/、docs/、CLAUDE.md 都不在；README.md、.env.example 在")
    found = "沒有任何資料庫" if code_only else "資料庫只有 data/mir.db（沒有 auth.db）"
    say(f"  .env 只有範本（{'、'.join(env_files)}）；{found}；uploads/、output/、data/backups/ 都沒有")
    check_against_git(bundle, names, code_only)
    check_topic_names(unpacked, names, seed)

    everything = bundle_tools.scan_tree(unpacked)
    dist = bundle_tools.scan_tree(unpacked / "web" / "dist")
    ok(everything.items == len(names), "掃描的檔案數不對")
    ok(dist.items >= 3, "web/dist 沒有掃到")
    areas = [(f"解壓後的全部檔案（{everything.items} 個）", everything)]
    without_literals = [dist]
    ok(not any("before-migrate" in n for n in names), "打包檔裡有升級前的備份檔")
    if not code_only:
        database = unpacked / "data" / "mir.db"
        ok(curation_tables(database) == list(CURATION_TABLES), "打包檔的資料庫沒有升級")
        ok(bundle_database.pending_changes(database) == [], "打包檔的資料庫結構還不是最新的")
        say("  打包檔的 data/mir.db 已升級（有 report_curation、curation_history，沒有待升級項目）；"
            "沒有任何 *.before-migrate-*.db")
        raw = bundle_tools.Scan()
        raw.add("data/mir.db（原始位元組）", database.read_bytes())
        values, tables = bundle_tools.scan_database(database)
        ok(tables >= 2 and values.items > 0, "沒有掃到資料表內容")
        areas += [(f"data/mir.db 原始位元組（{database.stat().st_size} bytes）", raw),
                  (f"data/mir.db 全部資料表的文字欄位（{tables} 個資料表加結構，{values.items} 個值）", values)]
        without_literals += [raw, values]
    areas.append((f"web/dist/ 全部檔案（{dist.items} 個）", dist))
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
    ok(all(scan.literals == [] for scan in without_literals), "資料庫或 web/dist 有開頭字樣")
    check_modes_names_and_line_endings(bundle, unpacked, work / f"gnu-{kind}")


def server_env(app_dir: Path) -> dict[str, str]:
    """Nothing from this computer's settings or keys reaches the test server."""
    drop = ("MIR_", "ANTHROPIC", "TAVILY", "COOKIE_SECURE", "DOCS_ENABLED", "TRUSTED_PROXIES",
            "DATABASE_URL", "PYTHONPATH", "VIRTUAL_ENV")
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith(drop)}
    return env | {"PYTHONPATH": str(app_dir / "src"), "PYTHONUTF8": "1", "PYTHONUNBUFFERED": "1"}


def home_env(app_dir: Path) -> dict[str, str]:
    """app_dir is <home>/mir, so the "~/mir/..." paths of .env.server.example work unchanged."""
    home = str(app_dir.parent)
    return {"HOME": home, "USERPROFILE": home}           # Linux reads HOME, Windows USERPROFILE


def write_env(app_dir: Path, seed: dict) -> None:
    """Only the login lines are filled in (and COOKIE_SECURE for plain http): the paths stay as shipped."""
    fill = {"MIR_ADMIN_USERNAME": f"'{seed['username']}'", "MIR_ADMIN_PASSWORD_HASH": f"'{seed['password_hash']}'",
            "MIR_SESSION_PEPPER": f"'{seed['pepper']}'", "COOKIE_SECURE": "false"}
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
    # The server adds one CSP <meta> to index.html (docs/features/csp_proxy.feature C-01); nothing else changes.
    csp_meta = re.compile(rb'<meta http-equiv="Content-Security-Policy" content="([^"]*)">')
    for path in pages:
        status, body, headers = request("GET", path)
        metas = csp_meta.findall(body)
        ok(status == 200 and len(metas) == 1 and csp_meta.sub(b"", body, count=1) == index,
           f"{path} 應該回 index.html 加一個 CSP meta，得到 {status}（meta {len(metas)} 個）")
        ok(headers["cache-control"] == "no-store", f"{path} 要 no-store")
        ok("default-src 'self'" in headers["content-security-policy"], f"{path} 要有 CSP")
        ok(b"default-src 'self'" in metas[0] and b"frame-ancestors" not in metas[0],
           f"{path} 的 CSP meta 要有 default-src 'self'、沒有 frame-ancestors")
    ok(b"<script>" not in index and b"<style" not in index, "index.html 有行內 script 或 style")
    say(f"  {len(pages)} 個頁面網址（含 / 和 /reports/1）回 index.html 加 CSP meta：no-store、有 CSP、沒有行內 script")
    assets = sorted((app_dir / "web" / "dist" / "assets").iterdir())
    check_head_and_trailing_slash(pages, f"/assets/{assets[0].name}")
    for asset in assets:
        status, body, headers = request("GET", f"/assets/{asset.name}")
        ok(status == 200 and body == asset.read_bytes(), f"/assets/{asset.name} 得到 {status}")
        if asset.suffix in (".js", ".css"):
            ok(headers["cache-control"] == LONG_CACHE, f"{asset.name} 要長期快取")
            expected = "text/javascript" if asset.suffix == ".js" else "text/css"
            ok(headers["content-type"].startswith(expected), f"{asset.name} content-type {headers['content-type']}")
        say(f"  /assets/{asset.name}：200，{headers['content-type']}，{headers['cache-control']}")


def check_head_and_trailing_slash(pages: tuple[str, ...], asset: str) -> None:
    def without_date(headers: dict) -> dict:
        return {k: v for k, v in headers.items() if k != "date"}

    for path in (*pages, asset):
        _status, _body, got = request("GET", path)
        status, body, head = request("HEAD", path)
        ok(status == 200 and body == b"" and without_date(head) == without_date(got), f"HEAD {path}：{status}")
    say(f"  HEAD：{len(pages)} 個頁面和 1 個 asset 都是 200，標頭和 GET 一樣")
    slashed = [f"{path}/" for path in (*pages, asset) if path != "/"]
    for path in slashed:
        for method in ("GET", "HEAD", "POST"):
            status, _body, headers = request(method, path)
            ok(status == 404 and "location" not in headers, f"{method} {path} 應該 404、不轉址，得到 {status}")
    say(f"  結尾多一個斜線：{len(slashed)} 個網址（含 /login/、/reports/1/）GET、HEAD、POST 都是 404，沒有 Location")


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


def sign_in(seed: dict) -> str:
    status, _b, headers = request("POST", "/api/auth/login", extra=BROWSER_LIKE,
                                  body={"username": seed["username"], "password": seed["password"]})
    ok(status == 204, f"登入失敗 {status}")
    return headers["set-cookie"].split(";")[0]


def check_filters(cookie: str, seed: dict) -> None:
    status, body, _h = request("GET", "/api/reports/filters", cookie=cookie)
    filters = json.loads(body)
    named = {t["id"]: t["name_zh"] for t in filters["topics"] if t["name_zh"] is not None}
    ok(status == 200 and filters["warning"] is None and named == VERIFY_TOPICS, f"篩選選項：{filters}")
    ok(seed["marker"].encode() not in body.upper(), "篩選選項含關鍵字清單的其他內容")
    say(f"  篩選選項：{len(named)} 個主題顯示中文名稱（來自 data/topic_names.json，沒有 Excel），沒有警告")


def check_curation(cookie: str) -> None:
    """Adopt, download the export, reject, undo: the write routes on the packed (upgraded) database."""
    status, body, _h = request("GET", "/api/curation/reports?summarized=true", cookie=cookie)
    ok(status == 200 and json.loads(body)["items"], f"挑選清單：{status}")
    report_id = json.loads(body)["items"][0]["id"]
    path = f"/api/reports/{report_id}/decision"
    status, _b, _h = request("PUT", path, cookie=cookie, body={"decision": "adopted"},
                             extra={"Origin": BROWSER_LIKE["Origin"]})
    ok(status == 403, f"沒有 X-MIR-Request 的寫入應該 403，得到 {status}")
    status, _b, _h = request("PUT", path, cookie=cookie, body={"decision": "adopted"},
                             extra=BROWSER_LIKE | {"Origin": "https://other.example.com"})
    ok(status == 403, f"別的來源的寫入應該 403，得到 {status}")

    def decide(decision: str) -> None:
        status, body, _h = request("PUT", path, cookie=cookie, body={"decision": decision}, extra=BROWSER_LIKE)
        ok(status == 200 and json.loads(body)["curation"]["decision"] == decision, f"{decision}：{status} {body!r}")

    decide("adopted")
    status, body, headers = request("GET", "/api/curation/export", cookie=cookie)
    ok(status == 200 and headers["content-type"] == "application/zip" and body.startswith(b"PK"),
       f"匯出：{status}")
    ok(zipfile.ZipFile(io.BytesIO(body)).testzip() is None, "匯出的 zip 壞掉")
    decide("rejected")
    decide("undecided")
    say(f"  挑選 API（#{report_id}）：沒有安全標頭或別的來源 403；採用 200；匯出 zip {len(body)} bytes、"
        "完整；不採用、改回未決定 200")


def check_login_flow(seed: dict, app_dir: Path, python: Path) -> int:
    for path in ("/api/reports", "/api/reports/1", "/api/activity", "/api/activity/stream", "/api/auth/me"):
        ok(request("GET", path)[0] == 401, f"未登入 {path} 應該 401")
    say("  未登入：資料 API 全部 401")
    credentials = {"username": seed["username"], "password": seed["password"]}
    status, _b, _h = request("POST", "/api/auth/login", extra=BROWSER_LIKE,
                             body=credentials | {"password": seed["password"] + "x"})
    ok(status == 401, "錯密碼應該 401")
    status, _b, headers = request("POST", "/api/auth/login", body=credentials, extra=BROWSER_LIKE)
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
    check_filters(cookie, seed)
    check_curation(cookie)
    row_id = read_one_event(cookie, app_dir, python)
    say(f"  即時動態（SSE）：另一個程序用 log_activity() 寫入第 {row_id} 筆，串流收到同一筆")
    check_blocked(cookie)
    ok(request("POST", "/api/auth/logout", cookie=cookie, body={}, extra=BROWSER_LIKE)[0] == 204, "登出")
    ok(request("GET", "/api/reports", cookie=cookie)[0] == 401, "登出後舊 cookie 應該 401")
    say("  登出：204；之後用舊 cookie 讀報告：401")
    return row_id


def browser_check(seed: dict) -> None:
    done = subprocess.run(["node", str(ROOT / "scripts" / "verify_csp_browser.mjs"), f"http://{HOST}:{PORT}"],
                          env=os.environ | {"VERIFY_USER": seed["username"], "VERIFY_PASSWORD": seed["password"]},
                          capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180)
    say(done.stdout.rstrip())
    ok(done.returncode == 0, f"瀏覽器檢查失敗：\n{done.stderr}")


@contextlib.contextmanager
def running_server(app_dir: Path, python: Path, seed: dict):
    """The server of the unpacked folder on port 8100. Afterwards its log must hold no secret."""
    log = app_dir / "server.log"
    with socket.socket() as probe:
        ok(probe.connect_ex((HOST, PORT)) != 0, f"連接埠 {PORT} 已經被占用")
    with log.open("wb") as handle:
        process = subprocess.Popen([str(python), "-m", "mir", "api", "--host", HOST, "--port", str(PORT)],
                                   cwd=app_dir, env=server_env(app_dir) | home_env(app_dir), stdout=handle,
                                   stderr=subprocess.STDOUT)
    try:
        wait_for_server(process, log)
        started = log.read_text(encoding="utf-8", errors="replace")
        ok(str((app_dir / "data" / "mir.db").resolve()) in started and "前端：" in started,
           "伺服器用的不是解壓資料夾：\n" + started)
        yield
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


def server_state(app_dir: Path) -> dict[str, str]:
    """What an update must keep: .env and both databases with their helper files."""
    files = [app_dir / ".env", *sorted((app_dir / "data").glob("mir.db*")),
             *sorted((app_dir / "data").glob("auth.db*"))]
    return {p.relative_to(app_dir).as_posix(): fingerprint(p)[0] for p in files}


def activity_ids(database: Path) -> list[int]:
    with closing(sqlite3.connect(f"{database.resolve().as_uri()}?mode=ro", uri=True)) as con:
        return [row[0] for row in con.execute("SELECT id FROM activity_log WHERE step = 'verify_deploy'")]


def rename_folder(source: Path, target: Path) -> None:
    for attempt in range(20):                # Windows releases the files of a stopped process slowly
        try:
            source.rename(target)
            return
        except PermissionError:
            if attempt == 19:
                raise
            time.sleep(0.5)


def migrate_server_database(app_dir: Path, python: Path) -> None:
    """The document's command, run in the server folder with its own .env (MIR_DB_PATH=~/mir/...)."""
    database = app_dir / "data" / "mir.db"
    rows_before = activity_ids(database)

    def run() -> str:
        done = subprocess.run([str(python), "-m", "mir.api", "migrate"], cwd=app_dir,
                              env=server_env(app_dir) | home_env(app_dir), capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=300)
        ok(done.returncode == 0 and f"資料庫：{database.resolve()}" in done.stdout,
           f"伺服器上的 migrate：{done.returncode}\n{done.stdout}\n{done.stderr}")
        return done.stdout

    first = run()
    ok("已新增：" in first and all(table in first for table in CURATION_TABLES), first)
    ok(curation_tables(database) == list(CURATION_TABLES) and activity_ids(database) == rows_before,
       "升級後少了資料表或紀錄")
    backups = sorted(database.parent.glob("mir.before-migrate-*.db"))
    ok(len(backups) == 1 and curation_tables(backups[0]) == [], f"升級前的備份：{backups}")
    ok("不需要升級" in run() and sorted(database.parent.glob("mir.before-migrate-*.db")) == backups,
       "第二次 migrate 應該什麼都不做")
    say("  更新後在伺服器執行 python -m mir.api migrate：第一次先備份、補上兩個表，原本紀錄還在；"
        "第二次顯示不需要升級、沒有多做備份")


def check_update(work: Path, seed: dict, app_dir: Path, python: Path, server_row: int) -> None:
    update = work / "mir-update.tar.gz"
    build_bundle(update, "-CodeOnly", "-KeywordsPath", seed["keywords"])
    scan_bundle(update, work, seed, code_only=True)

    # the row written during the live-activity check exists only in the server's database
    ok(activity_ids(app_dir / "data" / "mir.db") == [server_row], "伺服器資料庫裡應該有只有伺服器才有的紀錄")
    make_old_schema(app_dir / "data" / "mir.db")
    say("  模擬舊版伺服器：把伺服器資料庫的兩個挑選表拿掉（之後要靠更新步驟的 migrate 補回來）")
    saved = work / "server" / "mir-db-backup.db"
    subprocess.run([str(python), "scripts/bundle_tools.py", "copy-db", "data/mir.db", str(saved)], cwd=app_dir,
                   env=server_env(app_dir), check=True, capture_output=True, timeout=120)
    ok(activity_ids(saved) == [server_row], "備份裡沒有伺服器的紀錄")
    say("  更新前備份（部署文件的指令，在伺服器資料夾執行）：成功，備份含伺服器上新增的紀錄")

    # worst case: the update is unpacked straight over the existing installation
    over = work / "server" / "mir-over"
    (over / "data").mkdir(parents=True)
    for name in server_state(app_dir):
        shutil.copy2(app_dir / name, over / name)
    before = server_state(over)
    with tarfile.open(update) as tar:
        tar.extractall(over, filter="data")
    ok(server_state(over) == before, "解壓更新檔改到了資料庫或 .env")
    say(f"  直接解壓蓋在舊安裝上：{'、'.join(before)} 的內容（SHA-256）完全沒變")

    # the documented way: move the old folder aside, unpack, copy settings and databases back
    old = app_dir.with_name("mir-old")
    before = server_state(app_dir)
    rename_folder(app_dir, old)
    app_dir.mkdir()
    with tarfile.open(update) as tar:
        tar.extractall(app_dir, filter="data")
    ok(sorted(p.name for p in (app_dir / "data").iterdir()) == ["keywords.json", "topic_names.json"], "更新檔的 data/")
    for name in before:
        shutil.copy2(old / name, app_dir / name)
    ok(server_state(app_dir) == before, "複製回來的資料庫和 .env 不一樣")
    old_python = old / python.relative_to(app_dir)       # same requirements.txt: reuse that environment
    migrate_server_database(app_dir, old_python)
    with running_server(app_dir, old_python, seed):
        cookie = sign_in(seed)
        status, body, _h = request("GET", "/api/activity?limit=200", cookie=cookie)
        ok(status == 200 and any(item["id"] == server_row for item in json.loads(body)["items"]),
           f"更新後看不到伺服器原本的紀錄：{status} {body[:300]!r}")
        say(f"  照部署文件換資料夾後啟動：看得到更新前伺服器上的紀錄 #{server_row}（資料庫是伺服器原本那份）")
        check_filters(cookie, seed)


def verify(work: Path, seed: dict, browser: bool) -> None:
    source = Path(seed["db"])
    before = fingerprint(source)
    say("[1] 打包腳本：錯誤情況")
    check_script_fails_loudly(work, seed)
    say("[2] 打包（暫存假資料庫、假關鍵字清單）")
    bundle = work / "mir-bundle.tar.gz"
    build_bundle(bundle, "-DbPath", seed["db"], "-KeywordsPath", seed["keywords"])
    ok(fingerprint(source) == before, "打包改到了 -DbPath 的資料庫")
    ok(curation_tables(source) == [] and not list(source.parent.glob("*.before-migrate-*")),
       "-DbPath 的資料庫被升級了，或它旁邊多了升級備份")
    say("  -DbPath 是舊結構的假資料庫（沒有兩個挑選表）。打包前後 SHA-256 和修改時間都一樣，仍是舊結構，"
        "旁邊沒有升級備份（腳本只讀它，升級的是暫存資料夾裡的複本）")
    say("[3] 解壓後掃描，檢查權限和換行")
    scan_bundle(bundle, work, seed)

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
    with running_server(app_dir, python, seed):
        say("  伺服器啟動（讀解壓資料夾裡的資料庫和前端）；環境裡沒有任何 Claude、Tavily key")
        say("  .env 只填登入三行和 COOKIE_SECURE=false；四個 ~/mir 路徑照範本（家目錄指到暫存資料夾）")
        check_pages_and_assets(app_dir)
        check_blocked(None)
        server_row = check_login_flow(seed, app_dir, python)
        ok((app_dir / "data" / "auth.db").is_file(), "登入資料庫沒有建在 ~/mir/data/auth.db")
        if browser:
            say("[6] 用真的瀏覽器（Chromium）在 CSP 下操作一次")
            browser_check(seed)
    say("[7] 更新版本：只換程式的打包檔，伺服器的資料庫要原樣保留")
    check_update(work, seed, app_dir, python, server_row)


def _remove_read_only(function, path, _error) -> None:
    """Git marks its object files read-only, and Windows then refuses to delete them."""
    with contextlib.suppress(OSError):       # whatever is left over is reported by remove_folder
        os.chmod(path, stat.S_IWRITE)
        function(path)


def remove_folder(folder: Path) -> bool:
    for _ in range(10):                      # Windows releases the files of a stopped process slowly
        if folder.exists():
            shutil.rmtree(folder, onexc=_remove_read_only)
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
    parser.add_argument("--browser", action="store_true", help="also use the pages in headless Chromium")
    args = parser.parse_args()
    work = Path(tempfile.mkdtemp(prefix="mir-verify-")).resolve()
    seed = None
    code = 0
    try:
        seed = e2e_seed.create()
        make_old_schema(Path(seed["db"]))           # the bundle script must upgrade its copy of this
        seed["marker"] = "MK" + secrets.token_hex(8).upper()
        seed["keywords"] = str(make_marker_workbook(work / "MIR_報告關鍵字清單_假資料.xlsx", seed["marker"],
                                                    VERIFY_TOPICS))
        verify(work, seed, args.browser)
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
