"""Helpers for scripts/make_deploy_bundle.ps1.

  python scripts/bundle_tools.py check-out OUT --tracked-root DIR [--input FILE ...]
                                                          fail unless OUT may be (over)written: ends with .tar.gz,
                                                          its folder exists, and it is neither an input file nor
                                                          a file git tracks. Changes nothing
  python scripts/bundle_tools.py copy-db SOURCE TARGET [--migrate]
                                                          copy the report database with SQLite's backup API,
                                                          then require PRAGMA integrity_check = ok.
                                                          --migrate (the bundle script): upgrade a temporary
                                                          copy with "python -m mir.api migrate" first; SOURCE
                                                          is never upgraded. Without it the structure stays
                                                          (the server's backup before an update)
  python scripts/bundle_tools.py topic-names WORKBOOK OUT write the topic name file (ID and Chinese name of each
                                                          enabled topic; nothing else leaves the workbook)
  python scripts/bundle_tools.py keywords-json WORKBOOK OUT
                                                          write data/keywords.json for the scheduled run:
                                                          enabled topics, product line anchors, exclusion
                                                          and query rules; no notes, no disabled topics
  python scripts/bundle_tools.py pack OUT --archive A.tar [--archive B.tar] --folder DIR
                                                          write OUT (tar.gz): the entries of the git
                                                          archives plus the files of DIR
  python scripts/bundle_tools.py check [--code-only] BUNDLE.tar.gz
                                                          fail if the bundle holds a forbidden file or lacks a
                                                          needed file, or fails the key scan. --code-only: an
                                                          update bundle, which must hold no database at all

Key scan (lead and user decision, 2026-11-28), over every file in the bundle and over every text value in
every table of data/mir.db:
  (a) a key-shaped string (a key prefix followed by 8 or more key characters) always fails;
  (b) the bare prefix is allowed only on the two lines of src/mir/db.py that mask keys in the log.

Standard library only, except topic-names and keywords-json, which read the workbook with mir.keywords
(openpyxl), check, which parses data/keywords.json with mir.keywords, and copy-db --migrate, which needs
the project's packages (it runs the API's migrate command).
Exit code 1 on any problem. Found text is never printed, only where it is.
"""

from __future__ import annotations

import argparse
import os
import re
import sqlite3
import subprocess
import sys
import tarfile
import tempfile
from contextlib import closing
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

PROJECT_ROOT = Path(__file__).resolve().parents[1]
SRC = PROJECT_ROOT / "src"
sys.path.insert(0, str(SRC))

from mir import topic_names  # noqa: E402

DB_IN_BUNDLE = "data/mir.db"                  # only in the first-launch bundle, never in an update bundle
TOPICS_IN_BUNDLE = "data/topic_names.json"
KEYWORDS_IN_BUNDLE = "data/keywords.json"
DATA_FILES = (DB_IN_BUNDLE, TOPICS_IN_BUNDLE, KEYWORDS_IN_BUNDLE)
REQUIRED_TABLES = ("reports", "activity_log")
SHELL_FILES = ("run.sh", "post-restart.sh")
REQUIRED_FILES = (*SHELL_FILES, ".env.server.example", ".env.example", "README.md", "requirements.txt",
                  "src/mir/api/routes_web.py", "web/dist/index.html", TOPICS_IN_BUNDLE, KEYWORDS_IN_BUNDLE)
REQUIRED_PATTERNS = (r"web/dist/assets/[^/]+\.js", r"web/dist/assets/[^/]+\.css")
ALLOWED_ENV_NAMES = (".env.example", ".env.server.example")
FORBIDDEN_FOLDERS = ("uploads", "output", "node_modules", ".venv", ".git", "__pycache__", "Confidential")
# The server needs none of these; the exclusion list in make_deploy_bundle.ps1 leaves them out.
# This check is separate from that list on purpose.
FORBIDDEN_PREFIXES = ("docs/", "tests/")
FORBIDDEN_BASENAMES = ("CLAUDE.md",)
DATABASE_NAME = re.compile(r"\.(db|sqlite|sqlite3)(-wal|-shm|-journal)?$", re.IGNORECASE)
FORBIDDEN_SUFFIXES = (".xlsx", ".log", ".pid", ".tar", ".tar.gz", ".tgz")
# A real key has many characters after the prefix. The bare prefix appears in the code that masks keys.
BARE_PREFIXES = (b"sk-" + b"ant-", b"tv" + b"ly-")
KEY_LIKE = re.compile(b"(?:" + b"|".join(BARE_PREFIXES) + rb")[A-Za-z0-9_\-]{8,}")
BARE = re.compile(b"|".join(BARE_PREFIXES))
# The only lines that may hold a bare prefix: the patterns that mask keys. File and whole line must match.
REDACTION_FILE = "src/mir/db.py"
ALLOWED_LITERAL_LINES = tuple(b're.compile(r"' + prefix + rb'[A-Za-z0-9_\-]+"),' for prefix in BARE_PREFIXES)


class BundleError(Exception):
    pass


# ---------- output path ----------

def _same_file(a: Path, b: Path) -> bool:
    """True for another spelling of the same file too (relative path, letter case, link, short name)."""
    try:
        return os.path.samefile(a, b)
    except FileNotFoundError:
        return os.path.normcase(os.path.realpath(a)) == os.path.normcase(os.path.realpath(b))


def check_out_path(out: Path, inputs: list[Path], tracked_root: Path) -> None:
    """The bundle script deletes and rewrites OUT, so a typo must never point it at a file that matters."""
    out = Path(os.path.abspath(out))
    if not out.name.lower().endswith(".tar.gz"):
        raise BundleError(f"-OutPath 一定要以 .tar.gz 結尾：{out}")
    if not out.parent.is_dir():
        raise BundleError(f"-OutPath 的資料夾不存在（先建立它）：{out.parent}")
    if out.is_dir():
        raise BundleError(f"-OutPath 是一個資料夾，要給檔名：{out}")
    for item in inputs:
        if _same_file(out, item):
            raise BundleError(f"-OutPath 和輸入檔是同一個檔案，不能覆蓋：{out}（輸入：{item}）")
    done = subprocess.run(["git", "-C", str(tracked_root), "ls-files", "-z"], capture_output=True, timeout=120)
    if done.returncode != 0:
        raise BundleError(f"檢查 -OutPath 時 git ls-files 失敗：{done.stderr.decode('utf-8', 'replace').strip()}")
    if out.exists():
        for name in done.stdout.decode("utf-8").split("\0"):
            if name and _same_file(out, Path(tracked_root) / name):
                raise BundleError(f"-OutPath 是 Git 追蹤的檔案，不能覆蓋：{out}")


# ---------- database ----------

def integrity_check(con: sqlite3.Connection) -> list[str]:
    return [str(row[0]) for row in con.execute("PRAGMA integrity_check").fetchall()]


def copy_db(source: Path, target: Path) -> dict[str, int]:
    """Consistent copy of a database that may be open and in WAL mode. Returns the row counts.
    On any failure the target is removed."""
    source, target = Path(source).resolve(), Path(target).resolve()
    if not source.is_file():
        raise BundleError(f"找不到資料庫：{source}")
    if target.exists():
        raise BundleError(f"目的地已經有檔案，不覆蓋：{target}")
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        with closing(sqlite3.connect(f"{source.as_uri()}?mode=ro", uri=True)) as src:
            tables = {row[0] for row in src.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
            missing = [t for t in REQUIRED_TABLES if t not in tables]
            if missing:
                raise BundleError(f"{source.name} 不是 mir 的報告資料庫，缺少資料表：{', '.join(missing)}")
            with closing(sqlite3.connect(target)) as dst:
                src.backup(dst)
        with closing(sqlite3.connect(target)) as dst:
            dst.execute("PRAGMA journal_mode=DELETE")          # one file: no -wal / -shm to carry along
            result = integrity_check(dst)
            if result != ["ok"]:
                raise BundleError(f"資料庫複本的 PRAGMA integrity_check 不是 ok：{'; '.join(result[:5])}")
            return {t: dst.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0] for t in REQUIRED_TABLES}
    except sqlite3.Error as exc:
        target.unlink(missing_ok=True)
        raise BundleError(f"複製資料庫失敗（{source.name}）：{exc}") from exc
    except BundleError:
        target.unlink(missing_ok=True)
        raise


# ---------- database upgrade (only ever on a copy) ----------

def migrate_copy(path: Path) -> None:
    """Run "python -m mir.api migrate" on a temporary copy. The real database is never upgraded here:
    a file inside the project folder is refused, and both settings migrate could take a path from
    (MIR_DB_PATH, then DATABASE_URL) name the copy. .env does not override them."""
    path = Path(path).resolve()
    if path.is_relative_to(PROJECT_ROOT.resolve()):
        raise BundleError(f"拒絕升級專案資料夾裡的資料庫（只能升級暫存資料夾裡的複本）：{path}")
    if not path.is_file():
        raise BundleError(f"找不到要升級的複本：{path}")
    env = {k: v for k, v in os.environ.items() if k.upper() not in ("MIR_DB_PATH", "DATABASE_URL")}
    env |= {"MIR_DB_PATH": str(path), "DATABASE_URL": f"sqlite:///{path.as_posix()}",
            "PYTHONPATH": str(SRC), "PYTHONUTF8": "1"}
    done = subprocess.run([sys.executable, "-m", "mir.api", "migrate"], env=env, cwd=path.parent,
                          capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300)
    print((done.stdout + done.stderr).rstrip(), flush=True)
    if done.returncode != 0:
        raise BundleError(f"資料庫複本升級失敗（python -m mir.api migrate 結束代碼 {done.returncode}）：\n"
                          f"{(done.stdout + done.stderr).strip()}")
    if f"資料庫：{path}" not in done.stdout.splitlines():
        raise BundleError(f"migrate 沒有說它升級的是這個複本：{path}")


def copy_migrated_db(source: Path, target: Path) -> dict[str, int]:
    """The database for the first launch: SOURCE copied, upgraded to the current structure and copied
    again. migrate writes its own backup next to the database it upgrades, so it works in a folder of
    its own, and only the finished single file reaches TARGET."""
    from mir.api.database import pending_changes

    target = Path(target).resolve()
    with tempfile.TemporaryDirectory(prefix="mir-bundle-db-") as work:
        upgraded = Path(work) / "mir.db"
        copy_db(source, upgraded)
        migrate_copy(upgraded)
        counts = copy_db(upgraded, target)
    left = pending_changes(target)
    if left:
        target.unlink(missing_ok=True)
        raise BundleError(f"升級後的複本還缺：{'、'.join(left)}")
    return counts


# ---------- topic names ----------

def make_topic_names(workbook: Path, out: Path) -> int:
    """Only the ID and the Chinese name of each enabled topic are written. Returns the number of topics."""
    from mir.keywords import load_keyword_config

    workbook = Path(workbook)
    if not workbook.is_file():
        raise BundleError(f"找不到關鍵字清單：{workbook}")
    try:
        config = load_keyword_config(workbook)
        topic_names.write_topic_names({t.id: t.topic_zh for t in config.topics}, out)
    except Exception as exc:                          # openpyxl raises many types for a broken file
        raise BundleError(f"主題名稱檔做不出來（{workbook.name}）：{type(exc).__name__}: {exc}") from exc
    return len(config.topics)


def make_keywords_json(workbook: Path, out: Path) -> int:
    """data/keywords.json for the server: enabled topics, product line anchors, exclusion rules and query
    rules. Notes are left out and disabled topics never get in. Returns the number of topics."""
    from mir.keywords import load_keyword_config, write_keyword_json

    workbook = Path(workbook)
    if not workbook.is_file():
        raise BundleError(f"找不到關鍵字清單：{workbook}")
    try:
        config = load_keyword_config(workbook)
        write_keyword_json(config, out)
    except Exception as exc:                          # openpyxl raises many types for a broken file
        raise BundleError(f"關鍵字 JSON 做不出來（{workbook.name}）：{type(exc).__name__}: {exc}") from exc
    return len(config.topics)


# ---------- packing ----------
# The Windows tar cannot do this: it uses the Windows code page, so the Chinese file names in the git
# archive are skipped and it crashes (access violation) while writing. tarfile keeps them as UTF-8.

def _add(tar: tarfile.TarFile, info: tarfile.TarInfo, data, seen: dict[str, bool]) -> None:
    name = info.name.rstrip("/")
    if name in seen:
        if info.isdir() and seen[name]:
            return                                    # the same folder from two inputs: once is enough
        raise BundleError(f"同一個路徑打包兩次：{name}")
    if not (info.isdir() or info.isfile()):
        raise BundleError(f"只能打包一般檔案和資料夾：{name}")
    seen[name] = info.isdir()
    info.uid = info.gid = 0
    info.uname = info.gname = ""
    info.pax_headers = {}
    tar.addfile(info, data)


def pack(out: Path, archives: list[Path], folder: Path) -> int:
    """Entries of `archives` keep the file mode git recorded; files from `folder` get 644 (folders 755).
    Returns the number of entries. On any failure `out` is removed."""
    out, folder = Path(out), Path(folder)
    if not folder.is_dir():
        raise BundleError(f"找不到資料夾：{folder}")
    seen: dict[str, bool] = {}
    try:
        with tarfile.open(out, "w:gz", format=tarfile.PAX_FORMAT) as tar:
            for archive in archives:
                with tarfile.open(archive, "r:*") as source:
                    for member in source:
                        _add(tar, member, source.extractfile(member) if member.isfile() else None, seen)
            for path in sorted(folder.rglob("*")):
                if path.is_symlink():
                    raise BundleError(f"不打包連結：{path}")
                info = tar.gettarinfo(path, arcname=path.relative_to(folder).as_posix())
                info.mode = 0o755 if info.isdir() else 0o644
                if info.isfile():
                    with path.open("rb") as data:
                        _add(tar, info, data, seen)
                else:
                    _add(tar, info, None, seen)
    except Exception:
        out.unlink(missing_ok=True)
        raise
    return len(seen)


# ---------- key scan ----------

@dataclass(frozen=True)
class Literal:
    where: str                  # file name, or "table.column row N" for a database value
    line: int
    allowed: bool


@dataclass
class Scan:
    """Result of scanning one area. `items` counts the files or values looked at."""
    items: int = 0
    key_like: list[str] = field(default_factory=list)
    literals: list[Literal] = field(default_factory=list)

    def add(self, where: str, data: bytes, *, name: str | None = None) -> None:
        """Scan one file or value. `name` is the path in the bundle, when the data is a file."""
        self.items += 1
        if not BARE.search(data):
            return
        if KEY_LIKE.search(data):
            self.key_like.append(where)
        used: set[bytes] = set()                       # each allowed line counts once
        for number, line in enumerate(data.split(b"\n"), 1):
            found = len(BARE.findall(line))
            if not found:
                continue
            text = line.strip()
            allowed = (name == REDACTION_FILE and found == 1 and text in ALLOWED_LITERAL_LINES
                       and text not in used)
            used.add(text)
            self.literals += [Literal(where, number, allowed)] * found

    def problems(self) -> list[str]:
        out = [f"{where}：有像 API key 的字串（不印出內容）" for where in self.key_like]
        out += [f"{hit.where}：第 {hit.line} 行有 key 的開頭字樣，只允許 {REDACTION_FILE} 的兩行遮蔽規則"
                for hit in self.literals if not hit.allowed]
        return out


def scan_database(path: Path) -> tuple[Scan, int]:
    """Every value of every column of every table (and the schema text). SQLite can split a long value
    across pages, so a scan of the raw file alone can miss a string. Returns (scan, number of tables)."""
    scan = Scan()
    with closing(sqlite3.connect(f"{Path(path).resolve().as_uri()}?mode=ro", uri=True)) as con:
        con.text_factory = bytes                      # also reads text that is not valid UTF-8
        tables = [row[0].decode("utf-8") for row in
                  con.execute("SELECT name FROM sqlite_master WHERE type = 'table'")]
        for table in ["sqlite_master", *tables]:
            quoted = table.replace('"', '""')
            cursor = con.execute(f'SELECT * FROM "{quoted}"')
            columns = [item[0] for item in cursor.description]
            for number, row in enumerate(cursor, 1):
                for column, value in zip(columns, row):
                    if isinstance(value, bytes):      # TEXT and BLOB values
                        scan.add(f"{table}.{column} 第 {number} 筆", value)
    return scan, len(tables)


def scan_tree(folder: Path) -> Scan:
    """Every file below `folder`, for example an unpacked bundle."""
    scan = Scan()
    for path in sorted(Path(folder).rglob("*")):
        if path.is_file():
            name = path.relative_to(folder).as_posix()
            scan.add(name, path.read_bytes(), name=name)
    return scan


def _database_problems(data: bytes) -> list[str]:
    """Problems found in the values of a database held in memory."""
    with tempfile.TemporaryDirectory(prefix="mir-bundle-scan-") as folder:
        copy = Path(folder) / "scan.db"
        copy.write_bytes(data)
        try:
            scan, _tables = scan_database(copy)
        except sqlite3.Error as exc:
            return [f"{DB_IN_BUNDLE}：讀不出資料表內容，無法掃描（{exc}）"]
    return [f"{DB_IN_BUNDLE} 的 {problem}" for problem in scan.problems()]


# ---------- bundle check ----------

def _keywords_problems(data: bytes) -> list[str]:
    """data/keywords.json must load, and must carry no note: the notes stay in the workbook."""
    from mir.keywords import KeywordFileError, parse_keyword_json

    try:
        config = parse_keyword_json(data)
    except KeywordFileError as exc:
        return [f"{KEYWORDS_IN_BUNDLE}：{exc}"]
    noted = [t.id for t in config.topics if t.note]
    return [f"{KEYWORDS_IN_BUNDLE}：備註不能進打包檔（有備註的主題：{len(noted)} 個）"] if noted else []


@dataclass
class Report:
    files: int = 0
    problems: list[str] = field(default_factory=list)
    literals: list[Literal] = field(default_factory=list)     # every bare prefix found in a file


def forbidden_reason(name: str, *, code_only: bool = False) -> str | None:
    if code_only and name == DB_IN_BUNDLE:
        return "只換程式的打包檔不能有資料庫（解壓會蓋掉伺服器的資料庫）"
    path = PurePosixPath(name)
    base, parts = path.name, path.parts
    if name.startswith("/") or ".." in parts or "\\" in name:
        return "路徑會寫到解壓資料夾外面"
    # any letter case: Windows and macOS would treat ".ENV" or "confidential/" as the same name
    if base.lower().startswith(".env") and base not in ALLOWED_ENV_NAMES:
        return ".env 檔（可能有密碼或 key）"
    if base.lower().endswith(".pdf"):      # saved report PDFs (MIR_PDF_DIR) stay on the machine they were saved on
        return "PDF 檔（保存的完整報告不進打包檔）"
    if any(part.lower() in {folder.lower() for folder in FORBIDDEN_FOLDERS} for part in parts[:-1]):
        return "不該打包的資料夾"
    if name.startswith(FORBIDDEN_PREFIXES) or base in FORBIDDEN_BASENAMES:
        return "伺服器用不到的檔案（客戶文件、工作紀錄、測試）"
    if name != DB_IN_BUNDLE and DATABASE_NAME.search(base):
        return f"資料庫檔（只能有 {DB_IN_BUNDLE}）"
    if parts[0] == "data" and name not in DATA_FILES:
        return f"data/ 只能有 {'、'.join(DATA_FILES)}"
    if base.lower().endswith(FORBIDDEN_SUFFIXES):
        return "紀錄檔、Excel 或壓縮檔"
    return None


def check_bundle(bundle: Path, *, code_only: bool = False) -> Report:
    report = Report()
    scan = Scan()
    seen: set[str] = set()
    with tarfile.open(bundle, "r:*") as tar:
        for member in tar:
            if member.isdir():
                continue
            name = member.name.removeprefix("./")
            if name in seen:
                report.problems.append(f"{name}：打包了兩次")
            seen.add(name)
            report.files += 1
            reason = forbidden_reason(name, code_only=code_only)
            if reason:
                report.problems.append(f"{name}：{reason}")
            if not member.isfile():
                report.problems.append(f"{name}：不是一般檔案（連結或特殊檔）")
                continue
            data = tar.extractfile(member).read()
            scan.add(name, data, name=name)
            if name == DB_IN_BUNDLE:
                report.problems += _database_problems(data)
            if name == TOPICS_IN_BUNDLE:
                try:
                    topic_names.parse_topic_names(data)
                except topic_names.TopicNamesError as exc:
                    report.problems.append(f"{name}：{exc}")
            if name == KEYWORDS_IN_BUNDLE:
                report.problems += _keywords_problems(data)
            if name.endswith(".sh"):
                if member.mode & 0o777 != 0o755:
                    report.problems.append(f"{name}：權限要是 755，現在是 {member.mode & 0o777:o}")
                if b"\r" in data:
                    report.problems.append(f"{name}：換行要是 LF，現在有 CR")
    report.problems += scan.problems()
    report.literals = scan.literals
    required = REQUIRED_FILES if code_only else (*REQUIRED_FILES, DB_IN_BUNDLE)
    report.problems += [f"缺少檔案：{name}" for name in required if name not in seen]
    report.problems += [f"缺少前端建置檔：{pattern}" for pattern in REQUIRED_PATTERNS
                        if not any(re.fullmatch(pattern, name) for name in seen)]
    return report


# ---------- command line ----------

def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(prog="bundle_tools.py", description="deployment bundle helpers")
    sub = parser.add_subparsers(dest="command", required=True)
    check_out = sub.add_parser("check-out")
    check_out.add_argument("out")
    check_out.add_argument("--tracked-root", required=True)
    check_out.add_argument("--input", action="append", default=[])
    copy = sub.add_parser("copy-db")
    copy.add_argument("source")
    copy.add_argument("target")
    copy.add_argument("--migrate", action="store_true")
    names = sub.add_parser("topic-names")
    names.add_argument("workbook")
    names.add_argument("out")
    words = sub.add_parser("keywords-json")
    words.add_argument("workbook")
    words.add_argument("out")
    packer = sub.add_parser("pack")
    packer.add_argument("out")
    packer.add_argument("--archive", action="append", required=True)
    packer.add_argument("--folder", required=True)
    check = sub.add_parser("check")
    check.add_argument("bundle")
    check.add_argument("--code-only", action="store_true")
    args = parser.parse_args(argv)
    try:
        if args.command == "check-out":
            check_out_path(Path(args.out), [Path(p) for p in args.input], Path(args.tracked_root))
            return 0
        if args.command == "copy-db":
            make_copy = copy_migrated_db if args.migrate else copy_db
            counts = make_copy(Path(args.source), Path(args.target))
            upgraded = "，複本已升級到目前的結構" if args.migrate else ""
            print(f"資料庫複製完成，integrity_check = ok{upgraded}；reports {counts['reports']} 筆，"
                  f"activity_log {counts['activity_log']} 筆")
            return 0
        if args.command == "topic-names":
            count = make_topic_names(Path(args.workbook), Path(args.out))
            print(f"主題名稱檔完成：{count} 個主題，每個只有 ID 和中文名稱")
            return 0
        if args.command == "keywords-json":
            count = make_keywords_json(Path(args.workbook), Path(args.out))
            print(f"關鍵字 JSON 完成：{count} 個啟用主題，加產品線、排除與查詢規則；沒有備註、沒有停用的主題")
            return 0
        if args.command == "pack":
            count = pack(Path(args.out), [Path(a) for a in args.archive], Path(args.folder))
            print(f"打包完成：{count} 個項目")
            return 0
        report = check_bundle(Path(args.bundle), code_only=args.code_only)
    except (BundleError, OSError, tarfile.TarError) as exc:
        print(f"失敗：{exc}", file=sys.stderr)
        return 1
    print(f"打包檔共 {report.files} 個檔案")
    for hit in report.literals:
        verdict = "允許（遮蔽規則）" if hit.allowed else "不允許"
        print(f"key 開頭字樣：{hit.where} 第 {hit.line} 行，{verdict}")
    if report.problems:
        print(f"檢查沒有通過，{len(report.problems)} 個問題：", file=sys.stderr)
        for problem in report.problems:
            print(f"  - {problem}", file=sys.stderr)
        return 1
    print("檢查通過：沒有禁止的檔案；像 API key 的字串 0（含資料庫各欄位）；開頭字樣只在允許的遮蔽規則")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
