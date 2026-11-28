"""Helpers for scripts/make_deploy_bundle.ps1.

  python scripts/bundle_tools.py copy-db SOURCE TARGET    copy the report database with SQLite's backup API,
                                                          then require PRAGMA integrity_check = ok
  python scripts/bundle_tools.py pack OUT --archive A.tar [--archive B.tar] --folder DIR
                                                          write OUT (tar.gz): the entries of the git
                                                          archives plus the files of DIR
  python scripts/bundle_tools.py check BUNDLE.tar.gz      fail if the bundle holds a forbidden file or a
                                                          key-like string, or lacks a needed file

Standard library only. Exit code 1 on any problem. A found key is never printed, only the file name.
"""

from __future__ import annotations

import argparse
import re
import sqlite3
import sys
import tarfile
from contextlib import closing
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

DB_IN_BUNDLE = "data/mir.db"
REQUIRED_TABLES = ("reports", "activity_log")
SHELL_FILES = ("run.sh", "post-restart.sh")
REQUIRED_FILES = (*SHELL_FILES, ".env.server.example", "requirements.txt", "src/mir/api/routes_web.py",
                  "web/dist/index.html", DB_IN_BUNDLE)
REQUIRED_PATTERNS = (r"web/dist/assets/[^/]+\.js", r"web/dist/assets/[^/]+\.css")
ALLOWED_ENV_NAMES = (".env.example", ".env.server.example")
FORBIDDEN_FOLDERS = ("uploads", "output", "node_modules", ".venv", ".git", "__pycache__", "Confidential")
FORBIDDEN_PREFIXES = ("docs/requirements/", "docs/competition/")
DATABASE_NAME = re.compile(r"\.(db|sqlite|sqlite3)(-wal|-shm|-journal)?$", re.IGNORECASE)
FORBIDDEN_SUFFIXES = (".xlsx", ".log", ".pid", ".tar", ".tar.gz", ".tgz")
# A real key has many characters after the prefix. The bare prefix appears in the code that masks keys.
BARE_PREFIXES = (b"sk-" + b"ant-", b"tv" + b"ly-")
KEY_LIKE = re.compile(b"(?:" + b"|".join(BARE_PREFIXES) + rb")[A-Za-z0-9_\-]{8,}")


class BundleError(Exception):
    pass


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


# ---------- bundle check ----------

@dataclass
class Report:
    files: int = 0
    problems: list[str] = field(default_factory=list)
    bare_prefix_files: list[str] = field(default_factory=list)     # information only


def forbidden_reason(name: str) -> str | None:
    path = PurePosixPath(name)
    base, parts = path.name, path.parts
    if name.startswith("/") or ".." in parts or "\\" in name:
        return "路徑會寫到解壓資料夾外面"
    if base.startswith(".env") and base not in ALLOWED_ENV_NAMES:
        return ".env 檔（可能有密碼或 key）"
    if any(part in FORBIDDEN_FOLDERS for part in parts[:-1]):
        return "不該打包的資料夾"
    if name.startswith(FORBIDDEN_PREFIXES):
        return "客戶或主辦單位的內部文件"
    if name != DB_IN_BUNDLE and DATABASE_NAME.search(base):
        return f"資料庫檔（只能有 {DB_IN_BUNDLE}）"
    if parts[0] == "data" and name != DB_IN_BUNDLE:
        return f"data/ 只能有 {DB_IN_BUNDLE}"
    if base.lower().endswith(FORBIDDEN_SUFFIXES):
        return "紀錄檔、Excel 或壓縮檔"
    return None


def check_bundle(bundle: Path) -> Report:
    report = Report()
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
            reason = forbidden_reason(name)
            if reason:
                report.problems.append(f"{name}：{reason}")
            if not member.isfile():
                report.problems.append(f"{name}：不是一般檔案（連結或特殊檔）")
                continue
            data = tar.extractfile(member).read()
            if KEY_LIKE.search(data):
                report.problems.append(f"{name}：內容有像 API key 的字串（不印出內容）")
            elif any(prefix in data for prefix in BARE_PREFIXES):
                report.bare_prefix_files.append(name)
            if name in SHELL_FILES:
                if member.mode & 0o777 != 0o755:
                    report.problems.append(f"{name}：權限要是 755，現在是 {member.mode & 0o777:o}")
                if b"\r" in data:
                    report.problems.append(f"{name}：換行要是 LF，現在有 CR")
    report.problems += [f"缺少檔案：{name}" for name in REQUIRED_FILES if name not in seen]
    report.problems += [f"缺少前端建置檔：{pattern}" for pattern in REQUIRED_PATTERNS
                        if not any(re.fullmatch(pattern, name) for name in seen)]
    report.bare_prefix_files.sort()
    return report


# ---------- command line ----------

def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(prog="bundle_tools.py", description="deployment bundle helpers")
    sub = parser.add_subparsers(dest="command", required=True)
    copy = sub.add_parser("copy-db")
    copy.add_argument("source")
    copy.add_argument("target")
    packer = sub.add_parser("pack")
    packer.add_argument("out")
    packer.add_argument("--archive", action="append", required=True)
    packer.add_argument("--folder", required=True)
    check = sub.add_parser("check")
    check.add_argument("bundle")
    args = parser.parse_args(argv)
    try:
        if args.command == "copy-db":
            counts = copy_db(Path(args.source), Path(args.target))
            print(f"資料庫複製完成，integrity_check = ok；reports {counts['reports']} 筆，"
                  f"activity_log {counts['activity_log']} 筆")
            return 0
        if args.command == "pack":
            count = pack(Path(args.out), [Path(a) for a in args.archive], Path(args.folder))
            print(f"打包完成：{count} 個項目")
            return 0
        report = check_bundle(Path(args.bundle))
    except (BundleError, OSError, tarfile.TarError) as exc:
        print(f"失敗：{exc}", file=sys.stderr)
        return 1
    print(f"打包檔共 {report.files} 個檔案")
    if report.bare_prefix_files:
        print("只有 key 開頭字樣、後面不是 key 的檔案（遮蔽程式與說明文字，正常）："
              + "、".join(report.bare_prefix_files))
    if report.problems:
        print(f"檢查沒有通過，{len(report.problems)} 個問題：", file=sys.stderr)
        for problem in report.problems:
            print(f"  - {problem}", file=sys.stderr)
        return 1
    print("檢查通過：沒有禁止的檔案，沒有像 API key 的字串")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
