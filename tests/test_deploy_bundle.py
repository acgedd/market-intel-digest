"""Tests for the deployment bundle tools (scripts/bundle_tools.py) and the server files in deploy/.

Temporary files and fake data only: no real .env or mir.db is read, nothing goes to the internet.
"""

from __future__ import annotations

import importlib.util
import io
import json
import os
import re
import shutil
import socket
import sqlite3
import subprocess
import sys
import tarfile
import threading
import time
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
import uvicorn
from sqlalchemy import create_engine

from mir import db
from mir.api.app import create_app
from mir.api.config import ApiConfigError, load_api_settings
from mir.api.database import pending_changes
from mir.api.passwords import hash_password, new_pepper
from tests import e2e_seed

ROOT = Path(__file__).resolve().parents[1]
DEPLOY = ROOT / "deploy"
SHELL_FILES = ("run.sh", "post-restart.sh")

_spec = importlib.util.spec_from_file_location("bundle_tools", ROOT / "scripts" / "bundle_tools.py")
bundle_tools = importlib.util.module_from_spec(_spec)
sys.modules["bundle_tools"] = bundle_tools            # dataclass needs the module to be importable
_spec.loader.exec_module(bundle_tools)


# ---------- database copy ----------

def make_mir_db(path: Path) -> Path:
    engine = db.init_db(db.get_engine(f"sqlite:///{path.as_posix()}"))
    db.log_activity("search_query", reason="假資料", engine=engine)
    engine.dispose()
    return path


def test_copy_db_includes_rows_still_in_the_wal(tmp_path):
    """The backup API copies committed rows even before they reach the main file."""
    source = make_mir_db(tmp_path / "source.db")
    with closing(sqlite3.connect(source)) as writer:
        writer.execute("PRAGMA journal_mode=WAL")
        writer.execute("PRAGMA wal_autocheckpoint=0")
        with writer:
            writer.execute("INSERT INTO reports (url, status, internal_only, created_at, updated_at) "
                           "VALUES ('https://example.com/wal', 'new', 0, '2026-11-01', '2026-11-01')")
        target = tmp_path / "out" / "mir.db"
        counts = bundle_tools.copy_db(source, target)
    assert counts == {"reports": 1, "activity_log": 1}
    with closing(sqlite3.connect(target)) as con:
        assert con.execute("SELECT url FROM reports").fetchall() == [("https://example.com/wal",)]
        assert con.execute("PRAGMA integrity_check").fetchall() == [("ok",)]
        assert con.execute("PRAGMA journal_mode").fetchone()[0] == "delete"
    assert [p.name for p in target.parent.iterdir()] == ["mir.db"]


@pytest.mark.parametrize("journal_mode", ["wal", "delete"])
def test_copy_db_leaves_the_source_database_as_it_was(journal_mode, tmp_path):
    """-DbPath is only read: same bytes, same modification time. mir.db is in WAL mode; reading such a
    database makes SQLite create its -wal/-shm helper files, which then hold no changes."""
    folder = tmp_path / "real"
    folder.mkdir()
    source = make_mir_db(folder / "mir.db")
    db.get_engine(f"sqlite:///{source.as_posix()}").dispose()
    with closing(sqlite3.connect(source)) as con:
        assert con.execute(f"PRAGMA journal_mode={journal_mode}").fetchone()[0] == journal_mode
    os.utime(source, ns=(1_700_000_000_000_000_000,) * 2)
    before = (source.read_bytes(), source.stat().st_mtime_ns)
    bundle_tools.copy_db(source, tmp_path / "out" / "mir.db")
    assert (source.read_bytes(), source.stat().st_mtime_ns) == before
    others = {p.name for p in folder.iterdir()} - {"mir.db"}
    assert others <= ({"mir.db-wal", "mir.db-shm"} if journal_mode == "wal" else set())
    wal = folder / "mir.db-wal"
    assert not wal.exists() or wal.stat().st_size == 0


def test_copy_db_refuses_missing_source(tmp_path):
    with pytest.raises(bundle_tools.BundleError, match="找不到"):
        bundle_tools.copy_db(tmp_path / "nope.db", tmp_path / "out.db")
    assert not (tmp_path / "nope.db").exists() and not (tmp_path / "out.db").exists()


def test_copy_db_refuses_a_database_that_is_not_mir(tmp_path):
    other = tmp_path / "auth.db"
    with closing(sqlite3.connect(other)) as con, con:
        con.execute("CREATE TABLE sessions (token_hash TEXT)")
    with pytest.raises(bundle_tools.BundleError, match="reports"):
        bundle_tools.copy_db(other, tmp_path / "out.db")
    assert not (tmp_path / "out.db").exists()


def test_copy_db_refuses_a_broken_file(tmp_path):
    broken = tmp_path / "broken.db"
    broken.write_bytes(b"this is not a database" * 200)
    with pytest.raises(bundle_tools.BundleError):
        bundle_tools.copy_db(broken, tmp_path / "out.db")
    assert not (tmp_path / "out.db").exists()


def test_copy_db_fails_when_integrity_check_is_not_ok(tmp_path, monkeypatch):
    source = make_mir_db(tmp_path / "source.db")
    monkeypatch.setattr(bundle_tools, "integrity_check", lambda _con: ["row 1 missing from index"])
    with pytest.raises(bundle_tools.BundleError, match="integrity_check"):
        bundle_tools.copy_db(source, tmp_path / "out.db")
    assert not (tmp_path / "out.db").exists()


# ---------- the bundle's database is upgraded (python -m mir.api migrate), the input never ----------

CURATION_TABLES = {"report_curation", "curation_history"}


def make_old_db(path: Path, *, wal: bool = False) -> Path:
    """A database from before s21: reports and activity_log only, with one report."""
    path.parent.mkdir(parents=True, exist_ok=True)
    engine = create_engine(f"sqlite:///{path.as_posix()}")
    db.Base.metadata.create_all(engine, tables=[db.Report.__table__, db.ActivityLog.__table__])
    engine.dispose()
    with closing(sqlite3.connect(path)) as con:
        if wal:
            con.execute("PRAGMA journal_mode=WAL")
        with con:
            con.execute("INSERT INTO reports (url, status, internal_only, created_at, updated_at) "
                        "VALUES ('https://example.com/old', 'new', 0, '2026-11-01', '2026-11-01')")
    return path


def tables_of(path: Path) -> set[str]:
    with closing(sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)) as con:
        return {row[0] for row in con.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}


def state_of(folder: Path) -> dict[str, tuple[bytes, int]]:
    """Every file of a folder except SQLite's helper files, with content and modification time."""
    return {p.name: (p.read_bytes(), p.stat().st_mtime_ns) for p in folder.iterdir()
            if not p.name.endswith(("-wal", "-shm"))}


@pytest.mark.parametrize("wal", [False, True])
def test_copy_migrated_db_upgrades_only_the_copy(wal, tmp_path):
    source = make_old_db(tmp_path / "real" / "mir.db", wal=wal)
    os.utime(source, ns=(1_700_000_000_000_000_000,) * 2)
    before = state_of(source.parent)
    target = tmp_path / "out" / "mir.db"
    counts = bundle_tools.copy_migrated_db(source, target)
    assert CURATION_TABLES <= tables_of(target) and pending_changes(target) == []
    assert counts["reports"] == 1
    assert counts["activity_log"] == 1                      # the db_migrate row, on the copy only
    assert state_of(source.parent) == before                # no table, no row, no backup file next to it
    assert not CURATION_TABLES & tables_of(source)
    assert [p.name for p in target.parent.iterdir()] == ["mir.db"]     # the migrate backup stays out
    with closing(sqlite3.connect(target)) as con:
        assert con.execute("PRAGMA journal_mode").fetchone()[0] == "delete"
        assert con.execute("SELECT url FROM reports").fetchall() == [("https://example.com/old",)]


def test_copy_migrated_db_accepts_a_current_database(tmp_path):
    (tmp_path / "real").mkdir()
    source = make_mir_db(tmp_path / "real" / "mir.db")
    db.get_engine(f"sqlite:///{source.as_posix()}").dispose()
    counts = bundle_tools.copy_migrated_db(source, tmp_path / "out" / "mir.db")
    assert counts == {"reports": 0, "activity_log": 1}      # nothing to upgrade, no new row
    assert pending_changes(tmp_path / "out" / "mir.db") == []


def test_migrate_on_the_copy_ignores_settings_that_name_other_databases(tmp_path, monkeypatch):
    """MIR_DB_PATH or DATABASE_URL on this computer must not send the upgrade anywhere else."""
    named = make_old_db(tmp_path / "named" / "other.db")
    default = make_old_db(tmp_path / "default" / "other.db")
    monkeypatch.setenv("MIR_DB_PATH", str(named))
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{default.as_posix()}")
    before = (state_of(named.parent), state_of(default.parent))
    source = make_old_db(tmp_path / "real" / "mir.db")
    bundle_tools.copy_migrated_db(source, tmp_path / "out" / "mir.db")
    assert (state_of(named.parent), state_of(default.parent)) == before
    assert pending_changes(tmp_path / "out" / "mir.db") == []


def test_migrate_copy_gives_the_child_no_way_to_another_database(tmp_path, monkeypatch):
    copy = make_old_db(tmp_path / "mir.db")
    seen = {}

    def fake_run(command, **options):
        seen.update(command=command, env=options["env"])
        return subprocess.CompletedProcess(command, 0, stdout=f"資料庫：{copy.resolve()}\n完成。\n", stderr="")

    monkeypatch.setattr(bundle_tools.subprocess, "run", fake_run)
    bundle_tools.migrate_copy(copy)
    assert seen["command"][1:] == ["-m", "mir.api", "migrate"]
    assert seen["env"]["MIR_DB_PATH"] == str(copy.resolve())
    assert seen["env"]["DATABASE_URL"] == f"sqlite:///{copy.resolve().as_posix()}"
    assert seen["env"]["PYTHONPATH"] == str(ROOT / "src")


def test_migrate_copy_fails_if_the_output_names_another_database(tmp_path, monkeypatch):
    copy = make_old_db(tmp_path / "mir.db")
    monkeypatch.setattr(bundle_tools.subprocess, "run", lambda command, **_options: subprocess.CompletedProcess(
        command, 0, stdout="資料庫：C:/somewhere/else.db\n完成。\n", stderr=""))
    with pytest.raises(bundle_tools.BundleError, match="複本"):
        bundle_tools.migrate_copy(copy)


@pytest.mark.parametrize("relative", ["mir.db", "data/mir.db", "data/backups/snapshot.db"])
def test_migrate_copy_refuses_every_database_in_the_project_folder(relative, tmp_path, monkeypatch):
    project = tmp_path / "project"
    inside = make_old_db(project / relative)
    monkeypatch.setattr(bundle_tools, "PROJECT_ROOT", project)
    before = state_of(inside.parent)
    with pytest.raises(bundle_tools.BundleError, match="專案資料夾"):
        bundle_tools.migrate_copy(inside)
    assert state_of(inside.parent) == before


def test_copy_migrated_db_fails_loudly_when_migrate_fails(tmp_path, capsys):
    """An index that has a new table's name: creating that table fails."""
    source = make_old_db(tmp_path / "real" / "mir.db")
    with closing(sqlite3.connect(source)) as con, con:
        con.execute("CREATE INDEX report_curation ON reports(url)")
    before = state_of(source.parent)
    with pytest.raises(bundle_tools.BundleError, match="升級失敗"):
        bundle_tools.copy_migrated_db(source, tmp_path / "out" / "mir.db")
    assert not (tmp_path / "out" / "mir.db").exists() and state_of(source.parent) == before
    assert "report_curation" in capsys.readouterr().out     # migrate's own message is shown


def test_copy_migrated_db_fails_if_the_copy_is_still_old(tmp_path, monkeypatch):
    source = make_old_db(tmp_path / "real" / "mir.db")
    monkeypatch.setattr(bundle_tools, "migrate_copy", lambda _path: None)      # "migrated", but was not
    with pytest.raises(bundle_tools.BundleError, match="report_curation"):
        bundle_tools.copy_migrated_db(source, tmp_path / "out" / "mir.db")
    assert not (tmp_path / "out" / "mir.db").exists()


@pytest.mark.parametrize("migrate", [True, False])
def test_copy_db_command_upgrades_only_when_asked(migrate, tmp_path):
    """Without --migrate it is the server's backup command: the copy must keep the old structure."""
    source = make_old_db(tmp_path / "real" / "mir.db")
    target = tmp_path / "out" / "mir.db"
    arguments = ["copy-db", str(source), str(target)] + (["--migrate"] if migrate else [])
    assert bundle_tools.main(arguments) == 0
    assert (CURATION_TABLES <= tables_of(target)) is migrate
    assert not CURATION_TABLES & tables_of(source)


def test_the_script_upgrades_the_copy_and_never_calls_migrate_on_its_own():
    text = (ROOT / "scripts" / "make_deploy_bundle.ps1").read_text(encoding="utf-8-sig")
    assert ("@($tools, 'copy-db', $DbPath, (Join-Path $staging 'files\\data\\mir.db'), '--migrate')") in text
    assert "'mir.api'" not in text                          # only bundle_tools.py runs migrate, on the copy


# ---------- packing ----------

CHINESE_NAME = "docs/planning/ROADMAP_市場情資.md"


def test_pack_keeps_utf8_names_and_modes(tmp_path):
    """git archive output with Chinese file names crashes the Windows tar, so Python writes the bundle."""
    source = make_tar(tmp_path / "source.tar.gz", {CHINESE_NAME: (b"plan\n", 0o644)})
    server = make_tar(tmp_path / "server.tar.gz", {"run.sh": (b"#!/bin/sh\n", 0o755)})
    folder = tmp_path / "files"
    (folder / "data").mkdir(parents=True)
    (folder / "data" / "mir.db").write_bytes(b"db")
    out = tmp_path / "bundle.tar.gz"
    bundle_tools.pack(out, [source, server], folder)
    with tarfile.open(out) as tar:
        members = {m.name: m for m in tar}
        assert tar.extractfile(CHINESE_NAME).read() == b"plan\n"
    assert members["run.sh"].mode == 0o755
    assert members["data/mir.db"].mode == 0o644
    assert members["data"].isdir() and members["data"].mode == 0o755
    assert {(m.uid, m.gid, m.uname, m.gname) for m in members.values()} == {(0, 0, "", "")}


def test_pack_refuses_the_same_file_twice(tmp_path):
    source = make_tar(tmp_path / "source.tar.gz", {"data/mir.db": (b"old", 0o644)})
    folder = tmp_path / "files"
    (folder / "data").mkdir(parents=True)
    (folder / "data" / "mir.db").write_bytes(b"new")
    with pytest.raises(bundle_tools.BundleError, match="data/mir.db"):
        bundle_tools.pack(tmp_path / "bundle.tar.gz", [source], folder)
    assert not (tmp_path / "bundle.tar.gz").exists()


def exclusion_list() -> list[str]:
    """$ExcludeFromBundle in make_deploy_bundle.ps1."""
    text = (ROOT / "scripts" / "make_deploy_bundle.ps1").read_text(encoding="utf-8-sig")
    found = re.search(r"^\$ExcludeFromBundle = @\(([^)]*)\)", text, re.MULTILINE)
    assert found, "make_deploy_bundle.ps1 has no $ExcludeFromBundle list"
    return re.findall(r"'([^']+)'", found.group(1))


def head_archive(tmp_path: Path, *pathspecs: str) -> dict[str, bytes]:
    archive = tmp_path / "head.tar"
    command = ["git", "-C", str(ROOT), "archive", "--format=tar", "-o", str(archive), "HEAD", *pathspecs]
    subprocess.run(command, check=True)
    with tarfile.open(archive) as tar:
        return {m.name: tar.extractfile(m).read() for m in tar if m.isfile()}


def test_the_script_excludes_tests_docs_and_claude_md():
    assert exclusion_list() == ["tests/", "docs/", "CLAUDE.md"]


def test_a_plain_git_archive_stays_complete(tmp_path):
    """No export-ignore: GitHub "Download ZIP" is a git archive of HEAD and must keep every tracked file."""
    names = head_archive(tmp_path)                    # no pathspec, so only .gitattributes could drop files
    tracked = subprocess.run(["git", "-C", str(ROOT), "ls-tree", "-r", "-z", "--name-only", "HEAD"],
                             capture_output=True, check=True).stdout.decode("utf-8").split("\0")
    assert "tests/test_api.py" in names and "CLAUDE.md" not in names     # CLAUDE.md is local-only
    assert any(name.startswith("docs/") for name in names)
    assert set(names) == {name for name in tracked if name}


def test_tracked_files_that_go_into_the_bundle_pass_the_key_scan(tmp_path):
    """Fails early, not only when the bundle is built. Looks at the committed HEAD, like the bundle script,
    with the script's own exclusion list."""
    files = head_archive(tmp_path, "--", ".", *[f":(exclude){entry}" for entry in exclusion_list()])
    for name in ("src/mir/api/app.py", "requirements.txt", "README.md", ".env.example"):
        assert name in files
    assert not [n for n in files if n.startswith(("tests/", "docs/")) or n.endswith("CLAUDE.md")]
    scan = bundle_tools.Scan()
    for name, data in files.items():
        scan.add(name, data, name=name)
    assert scan.key_like == []
    # the only bare prefixes are the two masking patterns in db.py
    assert [(hit.where, hit.allowed) for hit in scan.literals] == [("src/mir/db.py", True)] * 2


# ---------- bundle check ----------

def database_bytes(*values: str, page_size: int = 4096) -> bytes:
    with closing(sqlite3.connect(":memory:")) as con:
        con.execute(f"PRAGMA page_size = {page_size}")
        con.execute("CREATE TABLE reports (id INTEGER PRIMARY KEY, extracted_text TEXT)")
        con.executemany("INSERT INTO reports (extracted_text) VALUES (?)", [(v,) for v in values])
        con.commit()
        return con.serialize()


def good_keywords_json() -> bytes:
    """A small, valid data/keywords.json (made from the keyword tests' synthetic workbook content)."""
    from mir.keywords import keyword_config_to_dict
    from tests.test_keywords_json import small_config

    return (json.dumps(keyword_config_to_dict(small_config()), ensure_ascii=False) + "\n").encode("utf-8")


def good_entries() -> dict[str, tuple[bytes, int]]:
    names = ["requirements.txt", "README.md", ".env.example", ".env.server.example", ".gitignore",
             "src/mir/api/routes_web.py", "web/dist/index.html", "web/dist/assets/index-a1.js",
             "web/dist/assets/index-b2.css"]
    entries = {name: (b"x\n", 0o644) for name in names}
    entries["data/mir.db"] = (database_bytes("plain report text"), 0o644)
    entries["data/topic_names.json"] = (b'[{"id": "MT-08", "name_zh": "name"}]\n', 0o644)
    entries["data/keywords.json"] = (good_keywords_json(), 0o644)
    for name in SHELL_FILES:
        entries[name] = (b"#!/bin/sh\necho ok\n", 0o755)
    return entries


def make_tar(path: Path, entries: dict[str, tuple[bytes, int]]) -> Path:
    with tarfile.open(path, "w:gz") as tar:
        for name, (data, mode) in entries.items():
            info = tarfile.TarInfo(name)
            info.size, info.mode = len(data), mode
            tar.addfile(info, io.BytesIO(data))
    return path


def test_check_accepts_a_good_bundle(tmp_path):
    report = bundle_tools.check_bundle(make_tar(tmp_path / "good.tar.gz", good_entries()))
    assert report.problems == []
    assert report.files == len(good_entries())


@pytest.mark.parametrize("name", [
    ".env", "web/.env", ".env.local", "deploy/.env.production", "auth.db", "data/auth.db", "mir.db",
    "data/backups/x.db", "src/old.sqlite", "data/mir.db-wal", "data/MIR_keywords.xlsx", "data/notes.txt",
    "uploads/a.pdf", "output/review.md", "docs/requirements/a.md", "docs/competition/a.pdf",
    "docs/planning/a.md", "tests/test_a.py", "CLAUDE.md", "web/CLAUDE.md", "docs/Confidential/a.txt",
    "web/node_modules/x/index.js", ".venv/pyvenv.cfg", ".git/config", "data/other_names.json",
    "server.log", "server.pid", "old/mir-bundle.tar.gz", "../outside.txt", "/etc/passwd",
])
def test_check_refuses_forbidden_files(name, tmp_path):
    entries = good_entries() | {name: (b"x", 0o644)}
    problems = bundle_tools.check_bundle(make_tar(tmp_path / "bad.tar.gz", entries)).problems
    assert any(name.lstrip("/") in p for p in problems), problems


@pytest.mark.parametrize("name", [
    ".ENV", "web/.Env", ".Env.local", "deploy/.ENV.production", ".ENV.EXAMPLE", ".Env.Server.Example",
    "confidential/a.txt", "CONFIDENTIAL/a.txt", "src/Confidential/a.py", "web/ConFidential/deep/a.txt",
])
def test_check_matches_env_files_and_confidential_in_any_letter_case(name, tmp_path):
    entries = good_entries() | {name: (b"x", 0o644)}
    problems = bundle_tools.check_bundle(make_tar(tmp_path / "bad.tar.gz", entries)).problems
    assert any(p.startswith(name + "：") for p in problems), problems


# ---------- -OutPath: checked before anything is deleted ----------

@pytest.fixture
def out_world(tmp_path):
    """Input files, a pretend project with one tracked file, and an older bundle."""
    root = tmp_path / "project"
    root.mkdir()
    subprocess.run(["git", "-C", str(root), "init", "-q"], check=True)
    tracked = root / "kept.tar.gz"
    tracked.write_bytes(b"tracked")
    subprocess.run(["git", "-C", str(root), "add", "kept.tar.gz"], check=True)
    inputs = {}
    for name in ("mir.db", "keywords.xlsx", "Snapshot.tar.gz"):       # the last one passes the name check
        inputs[name] = tmp_path / name
        inputs[name].write_bytes(name.encode())
    return tmp_path, root, tracked, inputs


def check_out_arguments(out, root, inputs) -> list[str]:
    arguments = ["check-out", str(out), "--tracked-root", str(root)]
    for path in inputs.values():
        arguments += ["--input", str(path)]
    return arguments


def snapshot_files(folder: Path) -> dict[str, bytes]:
    return {p.relative_to(folder).as_posix(): p.read_bytes() for p in sorted(folder.rglob("*"))
            if p.is_file() and ".git" not in p.parts}


@pytest.mark.parametrize("target, message", [
    ("mir.db", ".tar.gz"), ("keywords.xlsx", ".tar.gz"), ("new.tar", ".tar.gz"), ("new.gz", ".tar.gz"),
    ("new.zip", ".tar.gz"), ("new", ".tar.gz"), ("Snapshot.tar.gz", "同一個檔案"),
    ("project/kept.tar.gz", "Git 追蹤"), ("no-such-folder/new.tar.gz", "資料夾不存在"),
])
def test_check_out_refuses(target, message, out_world, capsys):
    work, root, _tracked, inputs = out_world
    before = snapshot_files(work)
    assert bundle_tools.main(check_out_arguments(work / target, root, inputs)) == 1
    error = capsys.readouterr().err
    assert "-OutPath" in error and message in error, error
    assert snapshot_files(work) == before and not (work / "no-such-folder").exists()


def test_check_out_refuses_another_spelling_of_an_input(out_world, capsys, monkeypatch):
    """Same file, not the same text: relative path, "..", another letter case (Windows), a hard link."""
    work, root, _tracked, inputs = out_world
    monkeypatch.chdir(work)
    os.link(inputs["Snapshot.tar.gz"], work / "second-name.tar.gz")
    spellings = [Path("Snapshot.tar.gz"), work / "project" / ".." / "Snapshot.tar.gz", work / "second-name.tar.gz"]
    if os.path.exists(work / "SNAPSHOT.TAR.GZ"):                      # case-insensitive file system
        spellings.append(work / "SNAPSHOT.TAR.GZ")
    for out in spellings:
        assert bundle_tools.main(check_out_arguments(out, root, inputs)) == 1, out
        assert "同一個檔案" in capsys.readouterr().err


def test_check_out_refuses_a_folder(out_world, capsys):
    work, root, _tracked, inputs = out_world
    (work / "folder.tar.gz").mkdir()
    assert bundle_tools.main(check_out_arguments(work / "folder.tar.gz", root, inputs)) == 1
    assert "資料夾" in capsys.readouterr().err


@pytest.mark.parametrize("target", ["new.tar.gz", "NEW.TAR.GZ", "older-bundle.tar.gz", "project/dist.tar.gz"])
def test_check_out_accepts_a_new_or_older_bundle_and_deletes_nothing(target, out_world):
    work, root, _tracked, inputs = out_world
    (work / "older-bundle.tar.gz").write_bytes(b"older")
    before = snapshot_files(work)
    assert bundle_tools.main(check_out_arguments(work / target, root, inputs)) == 0
    assert snapshot_files(work) == before


def test_check_out_fails_when_git_cannot_list_the_files(tmp_path, capsys):
    (tmp_path / "plain").mkdir()
    assert bundle_tools.main(["check-out", str(tmp_path / "x.tar.gz"), "--tracked-root", str(tmp_path / "plain")]) == 1
    assert "失敗" in capsys.readouterr().err


def test_the_script_checks_out_path_before_it_deletes_it():
    text = (ROOT / "scripts" / "make_deploy_bundle.ps1").read_text(encoding="utf-8-sig")
    code = text[text.index("#>"):]
    assert code.index("'check-out'") < code.index("Remove-Item -LiteralPath $OutPath")
    assert code.count("Remove-Item -LiteralPath $OutPath") == 1


def without_database(entries: dict) -> dict:
    return {name: value for name, value in entries.items() if name != "data/mir.db"}


def test_update_bundle_is_accepted_without_a_database(tmp_path):
    bundle = make_tar(tmp_path / "update.tar.gz", without_database(good_entries()))
    assert bundle_tools.check_bundle(bundle, code_only=True).problems == []
    assert bundle_tools.main(["check", "--code-only", str(bundle)]) == 0
    assert bundle_tools.main(["check", str(bundle)]) == 1          # not a first-launch bundle


@pytest.mark.parametrize("name", ["data/mir.db", "mir.db", "data/mir.db-wal"])
def test_update_bundle_refuses_any_database(name, tmp_path):
    entries = without_database(good_entries()) | {name: (database_bytes("x"), 0o644)}
    bundle = make_tar(tmp_path / "update.tar.gz", entries)
    problems = bundle_tools.check_bundle(bundle, code_only=True).problems
    assert any(p.startswith(name + "：") for p in problems), problems


def test_check_refuses_a_topic_name_file_with_more_than_two_fields(tmp_path):
    entries = good_entries()
    entries["data/topic_names.json"] = (b'[{"id": "MT-08", "name_zh": "a", "note": "b"}]', 0o644)
    problems = bundle_tools.check_bundle(make_tar(tmp_path / "bad.tar.gz", entries)).problems
    assert any(p.startswith("data/topic_names.json：") for p in problems), problems


@pytest.mark.parametrize("prefix", ["sk-" + "ant-", "tv" + "ly-"])
@pytest.mark.parametrize("where", ["data/mir.db", "web/dist/assets/index-a1.js", "src/mir/api/routes_web.py"])
def test_check_finds_key_like_strings_without_printing_them(prefix, where, tmp_path):
    secret = prefix + "Ab3dEf6h" * 4
    entries = good_entries() | {where: (f"head {secret} tail".encode(), 0o644)}
    problems = bundle_tools.check_bundle(make_tar(tmp_path / "bad.tar.gz", entries)).problems
    assert any(where in p for p in problems)
    assert all(secret not in p and "Ab3dEf6h" not in p for p in problems)


def masking_code(*lines: bytes) -> bytes:
    return b"_SECRET_PATTERNS = [\n" + b"".join(b"    " + line + b"\n" for line in lines) + b"]\n"


def test_check_allows_only_the_two_masking_lines_in_db_py(tmp_path):
    entries = good_entries() | {"src/mir/db.py": (masking_code(*bundle_tools.ALLOWED_LITERAL_LINES), 0o644)}
    report = bundle_tools.check_bundle(make_tar(tmp_path / "ok.tar.gz", entries))
    assert report.problems == []
    assert [(h.where, h.line, h.allowed) for h in report.literals] == [("src/mir/db.py", 2, True),
                                                                       ("src/mir/db.py", 3, True)]


FIRST, SECOND = bundle_tools.ALLOWED_LITERAL_LINES


@pytest.mark.parametrize("where, text", [
    ("src/mir/llm.py", masking_code(FIRST)),                              # the same line in another file
    ("src/mir/db.py", masking_code(FIRST, FIRST)),                        # a second copy of an allowed line
    ("src/mir/db.py", masking_code(SECOND + b"  # note")),                # the line with something added
    ("README.md", b"keys start with " + bundle_tools.BARE_PREFIXES[1] + b"\n"),
    ("web/dist/assets/index-a1.js", b"const hint = '" + bundle_tools.BARE_PREFIXES[0] + b"';\n"),
])
def test_check_refuses_every_other_bare_prefix(where, text, tmp_path):
    entries = good_entries() | {where: (text, 0o644)}
    problems = bundle_tools.check_bundle(make_tar(tmp_path / "bad.tar.gz", entries)).problems
    assert any(where in p and "開頭字樣" in p for p in problems), problems


@pytest.mark.parametrize("prefix", ["sk-" + "ant-", "tv" + "ly-"])
def test_check_reads_database_values_even_when_the_raw_file_hides_a_key(prefix, tmp_path):
    """SQLite splits a long value across pages: the key is then not one run of bytes in the file."""
    secret = prefix + "Ab3dEf6h" * 4
    for tail in range(400, 1000):                  # page breaks are counted from the end of the value
        raw = database_bytes("a" * 600 + " " + secret + " " + "b" * tail, page_size=512)
        if not bundle_tools.KEY_LIKE.search(raw):
            break
    else:
        pytest.fail("could not build a database whose raw bytes hide the key")
    entries = good_entries() | {"data/mir.db": (raw, 0o644)}
    problems = bundle_tools.check_bundle(make_tar(tmp_path / "bad.tar.gz", entries)).problems
    assert any("reports.extracted_text" in p and "像 API key" in p for p in problems), problems
    assert all("Ab3dEf6h" not in p for p in problems)


def test_scan_database_counts_tables_and_text_values(tmp_path):
    path = tmp_path / "mir.db"
    path.write_bytes(database_bytes("one", "two"))
    scan, tables = bundle_tools.scan_database(path)
    assert tables == 1 and scan.problems() == []
    assert scan.items >= 2 + 3                    # two report texts, and the schema text in sqlite_master


def test_check_refuses_a_database_it_cannot_read(tmp_path):
    entries = good_entries() | {"data/mir.db": (b"not a database" * 100, 0o644)}
    problems = bundle_tools.check_bundle(make_tar(tmp_path / "bad.tar.gz", entries)).problems
    assert any("無法掃描" in p for p in problems), problems


def test_scan_tree_looks_at_every_unpacked_file(tmp_path):
    secret = "tv" + "ly-" + "Ab3dEf6h" * 4
    (tmp_path / "a" / "b").mkdir(parents=True)
    (tmp_path / "a" / "b" / ".hidden").write_text(secret, encoding="utf-8")
    (tmp_path / "plain.txt").write_text("x", encoding="utf-8")
    scan = bundle_tools.scan_tree(tmp_path)
    assert scan.items == 2 and scan.key_like == ["a/b/.hidden"]


@pytest.mark.parametrize("missing", ["run.sh", "post-restart.sh", ".env.server.example", "requirements.txt",
                                     "README.md", ".env.example", "web/dist/index.html", "data/mir.db",
                                     "data/topic_names.json", "data/keywords.json",
                                     "web/dist/assets/index-a1.js"])
def test_check_requires_the_needed_files(missing, tmp_path):
    entries = good_entries()
    del entries[missing]
    assert bundle_tools.check_bundle(make_tar(tmp_path / "bad.tar.gz", entries)).problems


@pytest.mark.parametrize("data, mode", [(b"#!/bin/sh\r\necho ok\r\n", 0o755), (b"#!/bin/sh\necho ok\n", 0o644)])
def test_check_requires_lf_and_mode_755_for_shell_files(data, mode, tmp_path):
    for name in ("run.sh", "deploy/run.sh"):
        entries = good_entries() | {name: (data, mode)}
        problems = bundle_tools.check_bundle(make_tar(tmp_path / "b.tar.gz", entries)).problems
        assert any(p.startswith(name + "：") for p in problems), problems


# ---------- server files ----------

ENV_FIELDS = ("MIR_ADMIN_USERNAME", "MIR_ADMIN_PASSWORD_HASH", "MIR_SESSION_PEPPER", "COOKIE_SECURE",
              "DOCS_ENABLED", "MIR_DB_PATH", "MIR_AUTH_DB_PATH", "TRUSTED_PROXIES", "MIR_ALLOWED_ORIGINS",
              "MIR_WEB_DIST", "MIR_TOPIC_NAMES", "MIR_KEYWORDS", "MIR_SCHEDULER", "MIR_DEBUG_LOGIN_IP",
              "MIR_PDF_DIR")


def env_example() -> dict[str, str]:
    values = {}
    for line in (DEPLOY / ".env.server.example").read_text(encoding="utf-8").splitlines():
        if line.strip() and not line.startswith("#"):
            name, _, value = line.partition("=")
            values[name] = value
    return values


SERVER_PATHS = {                              # "~" = home of the account that runs the server
    "MIR_DB_PATH": "~/mir/data/mir.db",
    "MIR_AUTH_DB_PATH": "~/mir/data/auth.db",
    "MIR_WEB_DIST": "~/mir/web/dist",
    "MIR_TOPIC_NAMES": "~/mir/data/topic_names.json",
    "MIR_KEYWORDS": "~/mir/data/keywords.json",
}


def test_server_env_example_has_only_server_settings():
    values = env_example()
    assert tuple(sorted(values)) == tuple(sorted(ENV_FIELDS))
    assert values.pop("COOKIE_SECURE") == "true"
    assert values.pop("DOCS_ENABLED") == "false"
    assert values.pop("MIR_DEBUG_LOGIN_IP") == "false"
    assert values.pop("MIR_SCHEDULER") == "false"          # the user turns it on after the Tavily key is in
    assert {name: values.pop(name) for name in SERVER_PATHS} == SERVER_PATHS
    pdf_folder = values.pop("MIR_PDF_DIR")                 # saved report PDFs: outside ~/mir, which an update replaces
    assert pdf_folder.startswith("~/") and not (pdf_folder + "/").startswith("~/mir/")
    assert set(values.values()) == {""}          # the login lines, TRUSTED_PROXIES and MIR_ALLOWED_ORIGINS
    text = (DEPLOY / ".env.server.example").read_text(encoding="utf-8")
    assert "ANTHROPIC_API_KEY=" not in text and "TAVILY_API_KEY=" not in text


def test_server_env_template_needs_only_the_account_and_no_ai_key(tmp_path, monkeypatch):
    """With the bundle unpacked to ~/mir, filling in the three login lines is enough."""
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    app_dir = tmp_path / "mir"
    (app_dir / "web" / "dist" / "assets").mkdir(parents=True)
    (app_dir / "web" / "dist" / "assets" / "index-a1.js").write_text("x", encoding="utf-8")
    index = app_dir / "web" / "dist" / "index.html"
    index.write_text('<script src="/assets/index-a1.js"></script>', encoding="utf-8")
    (app_dir / "data").mkdir()
    (app_dir / "data" / "topic_names.json").write_text('[{"id": "MT-08", "name_zh": "a"}]', encoding="utf-8")
    env = env_example()
    with pytest.raises(ApiConfigError, match="登入設定"):     # empty account: the API refuses to start
        load_api_settings(env)
    env |= {"MIR_ADMIN_USERNAME": "someone", "MIR_ADMIN_PASSWORD_HASH": hash_password("x" * 16, n=2 ** 10),
            "MIR_SESSION_PEPPER": new_pepper()}
    settings = load_api_settings(env)
    assert (settings.cookie_secure, settings.docs_enabled) == (True, False)
    assert settings.db_path == (app_dir / "data" / "mir.db").resolve()
    assert settings.auth_db_path == (app_dir / "data" / "auth.db").resolve()
    assert settings.web_dist == (app_dir / "web" / "dist").resolve()
    assert settings.topic_names_path == (app_dir / "data" / "topic_names.json").resolve()
    assert settings.allowed_origins == ()
    index.unlink()                                # a web folder without index.html: refuse to start
    with pytest.raises(ApiConfigError, match="MIR_WEB_DIST.*index.html"):
        load_api_settings(env)


def test_the_api_reads_the_origins_name_of_the_server_env_example(tmp_path):
    (tmp_path / "mir.db").touch()
    settings = load_api_settings({
        "MIR_ADMIN_USERNAME": "someone", "MIR_ADMIN_PASSWORD_HASH": hash_password("x" * 16, n=2 ** 10),
        "MIR_SESSION_PEPPER": new_pepper(), "MIR_DB_PATH": str(tmp_path / "mir.db"),
        "MIR_ALLOWED_ORIGINS": "https://a.agent37.example,https://b.agent37.example"})
    assert settings.allowed_origins == ("https://a.agent37.example", "https://b.agent37.example")


def test_gitignore_has_no_repeated_line():
    lines = [line for line in (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
             if line.strip() and not line.startswith("#")]
    assert sorted(lines) == sorted(set(lines))


def test_root_env_example_leaves_the_deployment_settings_empty():
    lines = (ROOT / ".env.example").read_text(encoding="utf-8").splitlines()
    for name in ("MIR_WEB_DIST", "MIR_TOPIC_NAMES"):
        assert f"{name}=" in lines
        assert lines[lines.index(f"{name}=") - 1].startswith("#")


def test_gitignore_keeps_env_files_out_but_not_the_two_examples():
    def ignored(name: str) -> bool:
        return subprocess.run(["git", "-C", str(ROOT), "check-ignore", "-q", "--no-index", name]).returncode == 0
    assert ignored(".env") and ignored("deploy/.env") and ignored("deploy/.env.server")
    assert not ignored(".env.example") and not ignored("deploy/.env.server.example")


@pytest.mark.parametrize("name", SHELL_FILES + (".env.server.example",))
def test_server_files_use_lf(name):
    assert b"\r" not in (DEPLOY / name).read_bytes()


@pytest.mark.parametrize("name", SHELL_FILES)
def test_shell_files_are_executable_in_git(name):
    out = subprocess.run(["git", "-C", str(ROOT), "ls-files", "-s", f"deploy/{name}"],
                         capture_output=True, text=True, check=True).stdout
    assert out.startswith("100755 "), out or "not tracked by git"


def test_run_sh_keeps_proxy_headers_off():
    """run.sh starts the API through its own command line, which sets proxy_headers=False, one worker."""
    text = (DEPLOY / "run.sh").read_text(encoding="utf-8")
    assert "-m mir api" in text and "uvicorn mir" not in text and "--workers" not in text


# ---------- run.sh and post-restart.sh (needs a POSIX shell; Git Bash on Windows) ----------

def find_sh() -> str | None:
    found = shutil.which("sh")
    if found:
        return found
    git = shutil.which("git")
    if git:
        for base in Path(git).resolve().parents:
            candidate = base / "usr" / "bin" / "sh.exe"
            if candidate.is_file():
                return str(candidate)
    return None


SH = find_sh()
needs_sh = pytest.mark.skipif(SH is None, reason="沒有 POSIX shell（Windows 要裝 Git Bash）")

# "-c" is the health probe of post-restart.sh: it runs in a real Python. Everything else is "the server".
FAKE_PYTHON = """#!/bin/sh
if [ "$1" = "-c" ]; then exec "$MIR_TEST_PYTHON" "$@"; fi
echo "fake server $* PYTHONPATH=$PYTHONPATH" >> "$MIR_APP_DIR/started.txt"
if [ -f "$MIR_APP_DIR/crash" ]; then echo "fake config error"; exit 2; fi
i=0
while [ $i -lt 300 ]; do sleep 0.2; i=$((i + 1)); done
"""


class HealthServer:
    """Answers /api/health on 127.0.0.1 whenever `ready()` is true, else 503."""

    def __init__(self, port: int, ready=lambda: True):
        paths: list[str] = []

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):                                    # noqa: N802 (name set by http.server)
                paths.append(self.path)
                answer = 200 if ready() else 503
                self.send_response(answer if self.path == "/api/health" else 404)
                self.end_headers()

            def log_message(self, *args):
                pass

        self.paths = paths
        self.server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
        threading.Thread(target=self.server.serve_forever, args=(0.1,), daemon=True).start()

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


class FakeApp:
    def __init__(self, folder: Path):
        self.dir = folder
        python = folder / ".venv" / "bin" / "python"
        python.parent.mkdir(parents=True)
        python.write_text(FAKE_PYTHON, encoding="utf-8", newline="\n")
        python.chmod(0o755)
        (folder / ".env").write_text("# fake\n", encoding="utf-8")
        for name in SHELL_FILES:
            shutil.copyfile(DEPLOY / name, folder / name)
        bin_dir = str(Path(SH).parent)
        self.port = free_port()
        self.health: HealthServer | None = None
        self.env = os.environ | {"MIR_APP_DIR": folder.as_posix(), "MIR_START_WAIT": "8",
                                 "MIR_PORT": str(self.port), "MIR_TEST_PYTHON": Path(sys.executable).as_posix(),
                                 "PATH": bin_dir + os.pathsep + os.environ.get("PATH", "")}

    def script(self, name: str) -> str:
        return (self.dir / name).as_posix()

    def has_flock(self) -> bool:
        return subprocess.run([SH, "-c", "command -v flock"], env=self.env, capture_output=True).returncode == 0

    def sh(self, *args: str) -> subprocess.CompletedProcess:
        # output goes to a file: a pipe would stay open as long as the background server holds it
        out = self.dir / "call.out"
        with out.open("wb") as handle:
            done = subprocess.run([SH, *args], env=self.env, stdout=handle, stderr=subprocess.STDOUT, timeout=60)
        done.stdout = out.read_text(encoding="utf-8", errors="replace")
        return done

    def serve_health(self, after: float = 0.0) -> None:
        """The fake server's health address: answers `after` seconds after the fake server has started."""
        first_seen: list[float] = []

        def ready() -> bool:
            if not self.starts():
                return False
            first_seen.append(time.monotonic())
            return time.monotonic() - first_seen[0] >= after

        self.health = HealthServer(self.port, ready)

    def timed(self, name: str) -> tuple[subprocess.CompletedProcess, float]:
        began = time.monotonic()
        done = self.sh(self.script(name))
        return done, time.monotonic() - began

    def starts(self) -> list[str]:
        path = self.dir / "started.txt"
        return path.read_text(encoding="utf-8").splitlines() if path.exists() else []

    def stop(self) -> None:
        if (self.dir / "server.pid").exists():
            subprocess.run([SH, "-c", 'kill "$(cat "$MIR_APP_DIR/server.pid")" 2>/dev/null || true'],
                           env=self.env, timeout=20)
            time.sleep(0.5)

    def log(self) -> str:
        return (self.dir / "server.log").read_text(encoding="utf-8", errors="replace")


@pytest.fixture
def fake_app(tmp_path):
    app = FakeApp(tmp_path / "mir")
    yield app
    if app.health:
        app.health.close()
    app.stop()


@needs_sh
def test_post_restart_starts_once_and_returns_quickly(fake_app):
    del fake_app.env["MIR_START_WAIT"]                   # default: wait up to 20 s, return as soon as healthy
    fake_app.serve_health()
    first, seconds = fake_app.timed("post-restart.sh")
    assert first.returncode == 0, first.stdout
    assert seconds < 15
    second = fake_app.sh(fake_app.script("post-restart.sh"))
    third = fake_app.sh(fake_app.script("run.sh"))
    assert (second.returncode, third.returncode) == (0, 0), second.stdout + third.stdout
    assert "已經在執行" in third.stdout
    assert len(fake_app.starts()) == 1
    assert f"-m mir api --host 0.0.0.0 --port {fake_app.port}" in fake_app.starts()[0]
    assert "/src" in fake_app.starts()[0]
    assert "start" in fake_app.log()


def test_server_scripts_default_to_port_8000_and_20_seconds():
    run = (DEPLOY / "run.sh").read_text(encoding="utf-8")
    after_boot = (DEPLOY / "post-restart.sh").read_text(encoding="utf-8")
    assert 'PORT="${MIR_PORT:-8000}"' in run and 'PORT="${MIR_PORT:-8000}"' in after_boot
    assert 'WAIT="${MIR_START_WAIT:-20}"' in after_boot
    assert "http://127.0.0.1:$PORT/api/health" in after_boot


@needs_sh
def test_post_restart_waits_until_health_answers(fake_app):
    fake_app.serve_health(after=4.0)
    done, seconds = fake_app.timed("post-restart.sh")
    assert done.returncode == 0, done.stdout
    assert seconds >= 4
    assert fake_app.health.paths and set(fake_app.health.paths) == {"/api/health"}


@needs_sh
def test_post_restart_fails_when_health_never_answers(fake_app):
    """The program is alive but serves nothing: a command line check alone would call this a success."""
    fake_app.env["MIR_START_WAIT"] = "3"
    done, seconds = fake_app.timed("post-restart.sh")
    assert done.returncode == 1, done.stdout
    assert seconds >= 3
    assert "沒有回應" in done.stdout and "start" in done.stdout          # the last lines of server.log


@needs_sh
def test_post_restart_refuses_a_port_another_program_answers_on(fake_app):
    fake_app.health = HealthServer(fake_app.port)
    done = fake_app.sh(fake_app.script("post-restart.sh"))
    assert done.returncode == 1, done.stdout
    assert "別的程式" in done.stdout
    assert fake_app.starts() == []


@needs_sh
def test_run_sh_called_by_a_short_path_shows_the_full_path(fake_app):
    """The pid check looks for "$APP_DIR/run.sh", so run.sh restarts itself under that name."""
    short = fake_app.sh("-c", 'cd "$MIR_APP_DIR" && sh run.sh > short.out 2>&1 & echo $!')
    assert short.returncode == 0, short.stdout
    deadline = time.monotonic() + 20
    while not fake_app.starts() and time.monotonic() < deadline:
        time.sleep(0.2)
    assert len(fake_app.starts()) == 1
    again = fake_app.sh(fake_app.script("run.sh"))
    assert again.returncode == 0 and "已經在執行" in again.stdout, again.stdout


@needs_sh
def test_another_folders_run_sh_is_not_taken_for_this_server(fake_app):
    other = fake_app.dir / "other" / "run.sh"
    other.parent.mkdir()
    other.write_text("i=0\nwhile [ $i -lt 150 ]; do sleep 0.2; i=$((i + 1)); done\n", encoding="utf-8",
                     newline="\n")
    fake_app.sh("-c", 'sh "$MIR_APP_DIR/other/run.sh" > /dev/null 2>&1 & echo $! > "$MIR_APP_DIR/server.pid"')
    number = (fake_app.dir / "server.pid").read_text(encoding="utf-8").strip()
    assert fake_app.sh("-c", f"kill -0 {number}").returncode == 0, "the other script is not running"
    fake_app.serve_health()
    done = fake_app.sh(fake_app.script("post-restart.sh"))
    fake_app.sh("-c", f"kill {number} 2>/dev/null || true")
    assert done.returncode == 0, done.stdout
    assert len(fake_app.starts()) == 1


@needs_sh
def test_run_sh_started_many_times_at_once_starts_one_server(fake_app):
    (fake_app.dir / "server.pid").write_text("999999\n", encoding="utf-8")     # left over, as after a reboot
    outputs = [fake_app.dir / f"run{i}.out" for i in range(6)]
    handles = [path.open("wb") for path in outputs]
    running = [subprocess.Popen([SH, fake_app.script("run.sh")], env=fake_app.env, stdout=handle,
                                stderr=subprocess.STDOUT) for handle in handles]
    try:
        deadline = time.monotonic() + 40
        while time.monotonic() < deadline:
            if fake_app.starts() and sum(p.poll() is None for p in running) <= 1:
                break
            time.sleep(0.2)
        time.sleep(1)
        assert len(fake_app.starts()) == 1, fake_app.starts()
        finished = [(p.returncode, o.read_text(encoding="utf-8", errors="replace"))
                    for p, o in zip(running, outputs) if p.poll() is not None]
        assert len(finished) == 5, finished
        assert all(code == 0 and "已經在執行" in text for code, text in finished), finished
        assert fake_app.has_flock() or not (fake_app.dir / "server.lock.d").exists()
    finally:
        fake_app.stop()
        for process in running:
            if process.poll() is None:
                process.kill()
            process.wait(timeout=20)
        for handle in handles:
            handle.close()


@needs_sh
def test_a_lock_that_is_in_use_stops_a_second_start(fake_app):
    if fake_app.has_flock():
        pytest.skip("this system has flock; this is the fallback without it")
    (fake_app.dir / "server.lock.d").mkdir()
    fake_app.env["MIR_LOCK_WAIT"] = "2"
    done = fake_app.sh(fake_app.script("run.sh"))
    assert done.returncode != 0 and "server.lock.d" in done.stdout, done.stdout
    assert fake_app.starts() == [] and (fake_app.dir / "server.lock.d").exists()


@needs_sh
def test_a_lock_left_over_from_a_crash_is_cleared(fake_app):
    if fake_app.has_flock():
        pytest.skip("this system has flock; this is the fallback without it")
    lock = fake_app.dir / "server.lock.d"
    lock.mkdir()
    old = time.time() - 600
    os.utime(lock, (old, old))
    fake_app.serve_health()
    done = fake_app.sh(fake_app.script("post-restart.sh"))
    assert done.returncode == 0, done.stdout
    assert len(fake_app.starts()) == 1 and not lock.exists()


@needs_sh
@pytest.mark.parametrize("flock_status, starts", [(1, 0), (0, 1)])
def test_run_sh_uses_flock_when_the_system_has_it(fake_app, flock_status, starts):
    """With a stand-in for flock: only which way run.sh goes, not the real locking."""
    fake_bin = fake_app.dir / "fake-bin"
    fake_bin.mkdir()
    flock = fake_bin / "flock"
    flock.write_text(f'#!/bin/sh\nprintf "%s %s" "$1" "$2" >> "$MIR_APP_DIR/flock.txt"\nexit {flock_status}\n',
                     encoding="utf-8", newline="\n")
    flock.chmod(0o755)
    fake_app.env["PATH"] = str(fake_bin) + os.pathsep + fake_app.env["PATH"]
    if starts:
        fake_app.serve_health()
        done = fake_app.sh(fake_app.script("post-restart.sh"))
    else:
        done = fake_app.sh(fake_app.script("run.sh"))
        assert "已經在執行" in done.stdout
    assert done.returncode == 0, done.stdout
    assert (fake_app.dir / "flock.txt").read_text(encoding="utf-8").split() == ["-n", "9"]
    assert len(fake_app.starts()) == starts
    assert (fake_app.dir / "server.lock").exists() and not (fake_app.dir / "server.lock.d").exists()


@needs_sh
def test_stale_pid_file_does_not_block_a_start(fake_app):
    """After a reboot the pid file is left over; the number may belong to nothing or to another program."""
    (fake_app.dir / "server.pid").write_text("999999\n", encoding="utf-8")
    fake_app.serve_health()
    done = fake_app.sh((fake_app.dir / "post-restart.sh").as_posix())
    assert done.returncode == 0, done.stdout
    assert len(fake_app.starts()) == 1
    assert (fake_app.dir / "server.pid").read_text(encoding="utf-8").strip() != "999999"


@needs_sh
def test_post_restart_reports_a_server_that_died(fake_app):
    (fake_app.dir / "crash").write_text("", encoding="utf-8")
    fake_app.env["MIR_START_WAIT"] = "30"
    done, seconds = fake_app.timed("post-restart.sh")
    assert done.returncode == 1
    assert "沒有啟動" in done.stdout and "fake config error" in done.stdout
    assert seconds < 20                                  # it does not sit out the whole wait


@needs_sh
@pytest.mark.parametrize("missing", [".env", ".venv/bin/python"])
def test_run_sh_fails_loudly(fake_app, missing):
    (fake_app.dir / missing).unlink()
    done = fake_app.sh((fake_app.dir / "run.sh").as_posix())
    assert done.returncode != 0 and Path(missing).name in done.stdout
    assert fake_app.starts() == []


# ---------- the shell blocks of the deployment document, run as written in a pretend home folder ----------

DEPLOY_DOC = ROOT / "docs" / "planning" / "deploy_agent37.md"
SERVER_DATA = {".env": b"server settings", "data/mir.db": b"server database", "data/mir.db-wal": b"server wal",
               "data/auth.db": b"server logins"}


def deploy_doc_text() -> str:
    """The deployment document is kept on the developer's machine only (not in Git): skip where it is missing."""
    if not DEPLOY_DOC.exists():
        pytest.skip("deploy_agent37.md is a local-only document")
    return DEPLOY_DOC.read_text(encoding="utf-8")


def doc_block(marker: str) -> str:
    """The one sh block of the document that contains `marker`."""
    blocks = re.findall(r"^```sh\n(.*?)^```", deploy_doc_text(), re.MULTILINE | re.DOTALL)
    found = [block for block in blocks if marker in block]
    assert len(found) == 1, f"{len(found)} blocks contain {marker!r}"
    return found[0]


FIRST_INSTALL, SWAP = "tar -xzf ~/mir-bundle.tar.gz", "tar -xzf ~/mir-update.tar.gz"
HALF_DONE, ROLLBACK = "mir-half-", "mir-bad"
STOP, FIRST_PIP, UPDATE_START = "伺服器停好了", "套件安裝完成", "-m mir.api migrate"
ACCEPT_CURATION = "/api/curation/export"
MARKER_FILE = ".venv/mir-installed"           # written only after pip install succeeded


def stub(path: Path, body: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("#!/bin/sh\n" + body, encoding="utf-8", newline="\n")
    path.chmod(0o755)


class FakeHome:
    def __init__(self, folder: Path):
        self.scripts = folder
        self.home = folder / "home"
        self.home.mkdir()
        self.started: list[int] = []

    def install(self, name: str = "mir", *, venv: bool = True, installed: bool | None = None,
                files: dict[str, bytes] = SERVER_DATA) -> None:
        """installed: the marker written after pip succeeded. Default: there whenever the venv is.
        venv=True with installed=False is a half-installed version (pip failed)."""
        app = self.home / name
        app.mkdir(exist_ok=True)
        for relative, content in files.items():
            (app / relative).parent.mkdir(parents=True, exist_ok=True)
            (app / relative).write_bytes(content)
        if venv:
            stub(app / ".venv" / "bin" / "python", "")
        if venv if installed is None else installed:
            (app / MARKER_FILE).parent.mkdir(parents=True, exist_ok=True)
            (app / MARKER_FILE).write_bytes(b"")

    def tarball(self, name: str, entries: dict[str, bytes]) -> None:
        make_tar(self.home / name, {key: (value, 0o644) for key, value in entries.items()})

    def update_tarball(self, extra: dict[str, bytes] | None = None) -> None:
        self.tarball("mir-update.tar.gz",
                     {"data/topic_names.json": b"new names", "src/new.py": b"new code"} | (extra or {}))

    def env(self, *path_first: Path) -> dict[str, str]:
        folders = [str(folder) for folder in path_first] + [str(Path(SH).parent), os.environ.get("PATH", "")]
        return os.environ | {"HOME": self.home.as_posix(), "PATH": os.pathsep.join(folders)}

    def run(self, marker: str, *, text: str | None = None, typed: str = "", path_first: tuple = ()) -> str:
        """The document's block as written. `text` replaces it (a placeholder filled in); `typed` is
        what the person types when the block asks."""
        script = self.scripts / "block.sh"
        script.write_text(text or doc_block(marker), encoding="utf-8", newline="\n")
        done = subprocess.run([SH, script.as_posix()], env=self.env(*path_first), capture_output=True,
                              input=typed.encode("utf-8"), timeout=120, cwd=self.scripts)
        return (done.stdout + done.stderr).decode("utf-8", "replace")

    def start(self, *words: str) -> int:
        """A process whose command line ends with `words`, left running. Returns its shell PID."""
        pid_file = (self.home / "mir" / "server.pid")
        pid_file.parent.mkdir(exist_ok=True)
        command = ("sh -c 'while :; do sleep 1; done' x " + " ".join(words)
                   + f' > /dev/null 2>&1 & echo $! > "{pid_file.as_posix()}"; sleep 1')
        subprocess.run([SH, "-c", command], env=self.env(), check=True, timeout=30)
        pid = int(pid_file.read_text())
        self.started.append(pid)
        return pid

    def alive(self, pid: int) -> bool:
        return subprocess.run([SH, "-c", f"kill -0 {pid} 2>/dev/null"], env=self.env(), timeout=30).returncode == 0

    def tree(self) -> dict[str, bytes]:
        return snapshot_files(self.home)

    def data_of(self, name: str) -> dict[str, bytes]:
        return {relative: (self.home / name / relative).read_bytes() for relative in SERVER_DATA
                if (self.home / name / relative).is_file()}


@pytest.fixture
def fake_home(tmp_path):
    home = FakeHome(tmp_path)
    yield home
    for pid in home.started:
        subprocess.run([SH, "-c", f"kill {pid} 2>/dev/null || true"], env=home.env(), timeout=30)


@needs_sh
def test_doc_first_install_unpacks_once_and_stops_if_the_folder_exists(fake_home):
    assert "停止" in fake_home.run(FIRST_INSTALL)                     # nothing uploaded yet
    assert not (fake_home.home / "mir").exists()
    fake_home.tarball("mir-bundle.tar.gz", {"data/mir.db": b"first database"})
    assert "解壓完成" in fake_home.run(FIRST_INSTALL)
    (fake_home.home / "mir" / "data" / "mir.db").write_bytes(b"the server has written since")
    before = fake_home.tree()
    assert "停止" in fake_home.run(FIRST_INSTALL)
    assert fake_home.tree() == before


@needs_sh
@pytest.mark.parametrize("has_auth_db", [True, False])
def test_doc_update_keeps_the_server_data(has_auth_db, fake_home):
    files = {k: v for k, v in SERVER_DATA.items() if has_auth_db or k != "data/auth.db"}
    fake_home.install(files=files)
    fake_home.update_tarball()
    output = fake_home.run(SWAP)
    assert "換好了" in output, output
    assert fake_home.data_of("mir") == files and fake_home.data_of("mir-old") == files
    assert (fake_home.home / "mir" / "src" / "new.py").read_bytes() == b"new code"


@needs_sh
def test_doc_update_run_again_does_not_move_anything(fake_home):
    """Run twice by mistake: the new folder has no virtual environment yet, so nothing may move."""
    fake_home.install()
    fake_home.update_tarball()
    assert "換好了" in fake_home.run(SWAP)
    before = fake_home.tree()
    assert "停止" in fake_home.run(SWAP)
    assert fake_home.tree() == before
    assert fake_home.data_of("mir-old") == SERVER_DATA


@needs_sh
@pytest.mark.parametrize("state", ["no database", "no .env", "no venv", "pip failed", "no update file",
                                   "broken update file", "update file with a database"])
def test_doc_update_stops_before_moving_anything(state, fake_home):
    missing = {"no database": "data/mir.db", "no .env": ".env"}.get(state)
    fake_home.install(venv=state != "no venv", installed=state not in ("no venv", "pip failed"),
                      files={k: v for k, v in SERVER_DATA.items() if k != missing})
    fake_home.install("mir-old", files={"data/mir.db": b"an older backup"})
    if state == "broken update file":
        (fake_home.home / "mir-update.tar.gz").write_bytes(b"cut off upload")
    elif state != "no update file":
        fake_home.update_tarball({"data/mir.db": b"bundle database"}
                                 if state == "update file with a database" else None)
    before = fake_home.tree()
    output = fake_home.run(SWAP)
    assert "停止" in output and "換好了" not in output, output
    assert fake_home.tree() == before


@needs_sh
def test_doc_update_stops_while_the_server_runs(fake_home):
    fake_home.install()
    fake_home.update_tarball()
    env = os.environ | {"PATH": str(Path(SH).parent) + os.pathsep + os.environ.get("PATH", "")}
    pid_file = (fake_home.home / "mir" / "server.pid").as_posix()
    subprocess.run([SH, "-c", f'sleep 30 > /dev/null 2>&1 & echo $! > "{pid_file}"'], env=env, check=True,
                   timeout=30)
    try:
        before = fake_home.tree()
        output = fake_home.run(SWAP)
        assert "停止" in output and "還在執行" in output, output
        assert fake_home.tree() == before
    finally:
        subprocess.run([SH, "-c", f'kill "$(cat "{pid_file}")" 2>/dev/null || true'], env=env, timeout=30)


@needs_sh
def test_doc_half_done_update_puts_the_old_folder_back(fake_home):
    fake_home.install("mir-old")
    fake_home.install(venv=False, files={"data/topic_names.json": b"new names"})   # stopped before the copies
    output = fake_home.run(HALF_DONE)
    assert "放回" in output, output
    assert fake_home.data_of("mir") == SERVER_DATA and not (fake_home.home / "mir-old").exists()
    assert (fake_home.home / "mir" / ".venv" / "bin" / "python").exists()


@needs_sh
def test_doc_half_done_update_with_no_mir_folder_at_all(fake_home):
    fake_home.install("mir-old")
    assert "放回" in fake_home.run(HALF_DONE)
    assert fake_home.data_of("mir") == SERVER_DATA


@needs_sh
def test_doc_half_installed_new_version_is_not_complete(fake_home):
    """pip failed: the data and .venv/bin/python are there, the marker is not."""
    fake_home.install("mir-old")
    fake_home.install(venv=True, installed=False, files={k: b"copy " + v for k, v in SERVER_DATA.items()})
    output = fake_home.run(HALF_DONE)
    assert "放回" in output, output
    assert fake_home.data_of("mir") == SERVER_DATA and (fake_home.home / "mir" / MARKER_FILE).is_file()


@needs_sh
@pytest.mark.parametrize("state", ["complete install", "old folder without a database",
                                   "old folder where pip never finished", "no old folder"])
def test_doc_half_done_recovery_refuses_other_states(state, fake_home):
    fake_home.install(venv=state == "complete install")
    if state == "complete install":
        fake_home.install("mir-old")
    elif state == "old folder without a database":
        fake_home.install("mir-old", files={".env": b"x"})
    elif state == "old folder where pip never finished":
        fake_home.install("mir-old", installed=False)
    before = fake_home.tree()
    assert "停止" in fake_home.run(HALF_DONE)
    assert fake_home.tree() == before


@needs_sh
def test_doc_rollback_restores_the_old_folder(fake_home):
    fake_home.install("mir-old")
    fake_home.install(files={k: b"newer " + v for k, v in SERVER_DATA.items()})
    output = fake_home.run(ROLLBACK)
    assert "退回" in output, output
    assert fake_home.data_of("mir") == SERVER_DATA
    assert fake_home.data_of("mir-bad")["data/mir.db"] == b"newer server database"


@needs_sh
@pytest.mark.parametrize("old", [None, {"files": {".env": b"x"}}, {"installed": False}])
def test_doc_rollback_refuses_without_a_complete_old_folder(old, fake_home):
    """Rolling back twice, after a half-done update, or to a version whose pip failed must not move
    the real database away."""
    fake_home.install()
    if old is not None:
        fake_home.install("mir-old", **old)
    before = fake_home.tree()
    assert "停止" in fake_home.run(ROLLBACK)
    assert fake_home.tree() == before


@needs_sh
@pytest.mark.parametrize("block", [HALF_DONE, ROLLBACK])
def test_doc_recovery_blocks_stop_while_the_server_runs(block, fake_home):
    fake_home.install("mir-old")
    fake_home.install(venv=block == ROLLBACK)
    fake_home.start("-m", "mir", "api")
    before = fake_home.tree()
    output = fake_home.run(block)
    assert "停止" in output and "還在執行" in output, output
    assert fake_home.tree() == before


# ---------- stopping the server: only a process that really is this server ----------

@needs_sh
def test_doc_stop_without_a_pid_file_stops_nothing(fake_home):
    fake_home.install()
    assert "伺服器停好了" in fake_home.run(STOP)


@needs_sh
def test_doc_stop_kills_the_server(fake_home):
    fake_home.install()
    pid = fake_home.start("-m", "mir", "api", "--port", "8000")
    output = fake_home.run(STOP)
    assert "伺服器停好了" in output, output
    assert not fake_home.alive(pid) and not (fake_home.home / "mir" / "server.pid").exists()


@needs_sh
@pytest.mark.parametrize("words", [("some-other-program",), ("-m", "mir.api", "hash-password"),
                                   ("/home/someone/mir/run.sh",)])
def test_doc_stop_never_kills_a_process_that_is_not_the_server(words, fake_home):
    """After a reboot server.pid may name any program. run.sh just before it becomes the server is
    not killed either: the block says to try again."""
    fake_home.install()
    pid = fake_home.start(*words)
    output = fake_home.run(STOP)
    assert "停止：" in output and "伺服器停好了" not in output, output
    assert fake_home.alive(pid) and (fake_home.home / "mir" / "server.pid").exists()


def test_the_document_kills_only_inside_the_checked_stop_block():
    blocks = re.findall(r"^```sh\n(.*?)^```", deploy_doc_text(), re.MULTILINE | re.DOTALL)
    killing = [block for block in blocks if re.search(r"\bkill (?!-0)", block)]
    assert killing == [doc_block(STOP)]
    assert '*"-m mir api"*)' in doc_block(STOP)


# ---------- installing packages, then (update) upgrading the database, then starting ----------

LOGGING_PYTHON = """echo "python $* PYTHONPATH=${PYTHONPATH:-}" >> "$HOME/calls.log"
case "$*" in
    *"pip install"*) [ ! -f "$HOME/fail-pip" ] || exit 1 ;;
    *"mir.api migrate"*) [ ! -f "$HOME/fail-migrate" ] || exit 2 ;;
esac
"""


def fake_new_version(fake_home: FakeHome) -> Path:
    """~/mir right after unpacking: no venv yet. "uv python find 3.14" names a fake python3.14 whose
    "-m venv" makes a fake venv that logs calls. The system python3 (3.11 on Agent37) must not be used."""
    fake_home.install(venv=False)
    stub(fake_home.home / "mir" / "post-restart.sh", 'echo "post-restart" >> "$HOME/calls.log"\n')
    stub(fake_home.scripts / "fake-python", LOGGING_PYTHON)
    tools = fake_home.scripts / "bin"
    stub(tools / "python3.14",
         'mkdir -p .venv/bin && cp "$HOME/../fake-python" .venv/bin/python && chmod +x .venv/bin/python\n')
    stub(tools / "python3", 'echo "system python3 used" >&2; exit 1\n')
    stub(tools / "uv", 'case "$1 $2 $3" in\n'
                       '  "python install 3.14") exit 0 ;;\n'
                       f'  "python find 3.14") echo "{(tools / "python3.14").as_posix()}" ;;\n'
                       '  *) echo "unexpected uv $*" >&2; exit 1 ;;\n'
                       'esac\n')
    return tools


def calls(fake_home: FakeHome) -> list[str]:
    log = fake_home.home / "calls.log"
    return log.read_text(encoding="utf-8").splitlines() if log.is_file() else []


@needs_sh
@pytest.mark.parametrize("pip_fails", [False, True])
def test_doc_first_install_writes_the_marker_only_after_pip_succeeds(pip_fails, fake_home):
    tools = fake_new_version(fake_home)
    if pip_fails:
        (fake_home.home / "fail-pip").touch()
        (fake_home.home / "mir" / ".venv").mkdir()
        (fake_home.home / "mir" / MARKER_FILE).touch()               # left by an earlier try
    output = fake_home.run(FIRST_PIP, path_first=(tools,))
    assert (fake_home.home / "mir" / MARKER_FILE).is_file() is not pip_fails, output
    assert ("套件安裝完成" in output) is not pip_fails, output


@needs_sh
def test_doc_update_installs_upgrades_the_database_then_starts(fake_home):
    tools = fake_new_version(fake_home)
    output = fake_home.run(UPDATE_START, path_first=(tools,))
    assert [line.split(" PYTHONPATH=")[0] for line in calls(fake_home)] == [
        "python -m pip install -r requirements.txt", "python -m mir.api migrate", "post-restart"], output
    assert calls(fake_home)[1].endswith("PYTHONPATH=src")
    assert (fake_home.home / "mir" / MARKER_FILE).is_file()


@needs_sh
@pytest.mark.parametrize("failure, called, marker", [("fail-pip", 1, False), ("fail-migrate", 2, True)])
def test_doc_update_does_not_start_after_a_failure(failure, called, marker, fake_home):
    tools = fake_new_version(fake_home)
    (fake_home.home / failure).touch()
    output = fake_home.run(UPDATE_START, path_first=(tools,))
    assert "停止：" in output and "11.5" in output, output
    assert len(calls(fake_home)) == called and "post-restart" not in calls(fake_home)
    assert (fake_home.home / "mir" / MARKER_FILE).is_file() is marker


def test_the_document_explains_the_migrate_messages():
    from mir.api import cli
    text, source = deploy_doc_text(), Path(cli.__file__).read_text(encoding="utf-8")
    for message in ("資料庫已經是最新，不需要升級", "升級前的備份", "已新增：", "沒有升級：", "升級失敗",
                    "資料庫沒有被改"):
        assert message in source and message in text, message


def test_the_document_and_env_example_use_the_new_origins_name_only():
    for path in (DEPLOY_DOC, DEPLOY / ".env.server.example"):
        if path == DEPLOY_DOC and not path.exists():
            continue                                    # local-only document; the env example is always checked
        text = path.read_text(encoding="utf-8")
        assert "MIR_ALLOWED_ORIGINS" in text, path.name
        assert not re.search(r"(?<!MIR_)ALLOWED_ORIGINS", text), path.name
        assert "X-Forwarded-Host" in text and "請求來源不符" in text, path.name


def test_the_acceptance_list_checks_the_https_login_and_says_what_to_do_on_403():
    text = deploy_doc_text()
    checklist = text.split("## 10. 驗收清單", 1)[1].split("### 10.1", 1)[0]
    [step] = [line for line in checklist.splitlines() if line.startswith("- [ ]") and "403" in line]
    assert "Safari" in step and "https://" in step and "10.2" in step
    help_text = text.split("### 10.2", 1)[1].split("## 11.", 1)[0]
    for needed in ("server.log", "TRUSTED_PROXIES", "MIR_ALLOWED_ORIGINS", "停止伺服器", "post-restart.sh",
                   "再登入一次"):
        assert needed in help_text, needed
    # the words of the server log line the steps tell the reader to look for are the API's own
    security = (ROOT / "src" / "mir" / "api" / "security.py").read_text(encoding="utf-8")
    for words in ("請求來源不符", "Origin=", "比對的主機="):
        assert words in help_text and words in security, words


# ---------- acceptance: adopt, export, undo, through the real API with curl ----------

URL_PLACEHOLDER = 'URL="https://把這裡換成公開網址"'


@pytest.fixture
def live_api(fake_home):
    """A real server with seeded fake reports and a random account; ~/mir/.venv/bin/python is this Python."""
    seed = e2e_seed.create()
    settings = load_api_settings({
        "MIR_ADMIN_USERNAME": seed["username"], "MIR_ADMIN_PASSWORD_HASH": seed["password_hash"],
        "MIR_SESSION_PEPPER": seed["pepper"], "COOKIE_SECURE": "false", "DOCS_ENABLED": "false",
        "MIR_DB_PATH": seed["db"], "MIR_AUTH_DB_PATH": seed["auth_db"]})
    app = create_app(settings)
    writes: list[tuple[str, str, str | None, str | None]] = []   # method, path, Origin, X-MIR-Request

    async def recording(scope, receive, send):
        if scope["type"] == "http" and scope["method"] != "GET":
            headers = {name.decode(): value.decode() for name, value in scope["headers"]}
            writes.append((scope["method"], scope["path"], headers.get("origin"), headers.get("x-mir-request")))
        await app(scope, receive, send)

    server = uvicorn.Server(uvicorn.Config(recording, host="127.0.0.1", port=0, log_level="warning",
                                           proxy_headers=False))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    try:
        deadline = time.monotonic() + 20
        while not server.started:
            assert thread.is_alive() and time.monotonic() < deadline, "測試伺服器沒有啟動"
            time.sleep(0.02)
        stub(fake_home.home / "mir" / ".venv" / "bin" / "python",
             f'exec "{Path(sys.executable).as_posix()}" "$@"\n')
        yield seed | {"url": f"http://127.0.0.1:{server.servers[0].sockets[0].getsockname()[1]}",
                      "writes": writes}
    finally:
        server.should_exit = True
        thread.join(timeout=10)
        for engine in (app.state.engine, app.state.auth_log_engine, app.state.write_engine):
            engine.dispose()                       # Windows cannot delete a database that is still open
        shutil.rmtree(seed["dir"])                 # a leftover folder is a test failure, not silence


SEEDED_DECISIONS = [(rid, "adopted") for rid in e2e_seed.ADOPTED_IDS]      # reports the e2e seed adopts (s22)


def decisions(path: str) -> tuple[list, list]:
    """(decision now of every report that has one, the history of decisions in order)."""
    with closing(sqlite3.connect(f"{Path(path).as_uri()}?mode=ro", uri=True)) as con:
        now = con.execute("SELECT report_id, decision FROM report_curation WHERE decision IS NOT NULL").fetchall()
        history = con.execute("SELECT old_value, new_value FROM curation_history ORDER BY id").fetchall()
    return now, history


def acceptance_block(url: str) -> str:
    block = doc_block(ACCEPT_CURATION)
    assert URL_PLACEHOLDER in block
    return block.replace(URL_PLACEHOLDER, f'URL="{url}"')


@needs_sh
@pytest.mark.skipif(shutil.which("curl") is None, reason="沒有 curl")
def test_doc_curation_acceptance_adopts_exports_and_undoes(live_api, fake_home):
    output = fake_home.run(ACCEPT_CURATION, text=acceptance_block(live_api["url"] + "/"),
                           typed=f"{live_api['username']}\n{live_api['password']}\n")
    assert "採用與匯出驗收通過" in output, output
    assert live_api["password"] not in output
    now, history = decisions(live_api["db"])
    # only what the seed adopted is left: the acceptance script undoes its own change
    assert sorted(now) == SEEDED_DECISIONS and history == [(None, "adopted"), ("adopted", None)], (now, history)
    # login and logout send what a browser page sends too, so the same origin check can cover them
    writes = live_api["writes"]
    assert [path.rsplit("/", 1)[1] for _m, path, _o, _h in writes] == ["login", "decision", "decision", "logout"]
    assert {(origin, header) for _m, _p, origin, header in writes} == {(live_api["url"], "1")}, writes


@needs_sh
@pytest.mark.skipif(shutil.which("curl") is None, reason="沒有 curl")
def test_doc_curation_acceptance_stops_on_a_wrong_password(live_api, fake_home):
    output = fake_home.run(ACCEPT_CURATION, text=acceptance_block(live_api["url"]),
                           typed=f"{live_api['username']}\nnot-the-password\n")
    assert "停止：登入失敗（401）" in output and "驗收通過" not in output, output
    now, history = decisions(live_api["db"])
    assert sorted(now) == SEEDED_DECISIONS and history == []


@needs_sh
@pytest.mark.parametrize("url", [None, "http://mir.example.com"])
def test_doc_curation_acceptance_never_sends_the_password_without_https(url, fake_home):
    text = doc_block(ACCEPT_CURATION) if url is None else acceptance_block(url)
    output = fake_home.run(ACCEPT_CURATION, text=text, typed="someone\nsomething\n")
    assert "停止：" in output and "帳號：" not in output, output
