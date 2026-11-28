"""Tests for the deployment bundle tools (scripts/bundle_tools.py) and the server files in deploy/.

Temporary files and fake data only: no real .env or mir.db is read, nothing goes to the internet.
"""

from __future__ import annotations

import importlib.util
import io
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tarfile
import time
from contextlib import closing
from pathlib import Path

import pytest

from mir import db
from mir.api.config import ApiConfigError, load_api_settings
from mir.api.passwords import hash_password, new_pepper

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
    assert "CLAUDE.md" in names and "tests/test_api.py" in names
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


def good_entries() -> dict[str, tuple[bytes, int]]:
    names = ["requirements.txt", "README.md", ".env.example", ".env.server.example", ".gitignore",
             "src/mir/api/routes_web.py", "web/dist/index.html", "web/dist/assets/index-a1.js",
             "web/dist/assets/index-b2.css"]
    entries = {name: (b"x\n", 0o644) for name in names}
    entries["data/mir.db"] = (database_bytes("plain report text"), 0o644)
    entries["data/topic_names.json"] = (b'[{"id": "MT-08", "name_zh": "name"}]\n', 0o644)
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
                                     "data/topic_names.json", "web/dist/assets/index-a1.js"])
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
              "DOCS_ENABLED", "MIR_DB_PATH", "MIR_AUTH_DB_PATH", "TRUSTED_PROXIES", "MIR_WEB_DIST",
              "MIR_TOPIC_NAMES")


def env_example() -> dict[str, str]:
    values = {}
    for line in (DEPLOY / ".env.server.example").read_text(encoding="utf-8").splitlines():
        if line.strip() and not line.startswith("#"):
            name, _, value = line.partition("=")
            values[name] = value
    return values


def test_server_env_example_has_only_server_settings():
    values = env_example()
    assert tuple(sorted(values)) == tuple(sorted(ENV_FIELDS))
    assert values.pop("COOKIE_SECURE") == "true"
    assert values.pop("DOCS_ENABLED") == "false"
    assert set(values.values()) == {""}
    text = (DEPLOY / ".env.server.example").read_text(encoding="utf-8")
    assert "ANTHROPIC_API_KEY=" not in text and "TAVILY_API_KEY=" not in text


def test_server_env_filled_in_starts_without_any_ai_key(tmp_path):
    """The dashboard needs no Claude or Tavily key."""
    env = env_example()
    with pytest.raises(ApiConfigError):          # empty account: the API refuses to start
        load_api_settings(env)
    env |= {"MIR_ADMIN_USERNAME": "someone", "MIR_ADMIN_PASSWORD_HASH": hash_password("x" * 16, n=2 ** 10),
            "MIR_SESSION_PEPPER": new_pepper(), "MIR_DB_PATH": str(tmp_path / "mir.db")}
    settings = load_api_settings(env)
    assert (settings.cookie_secure, settings.docs_enabled, settings.web_dist) == (True, False, None)
    assert settings.topic_names_path is None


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

FAKE_PYTHON = """#!/bin/sh
echo "fake server $* PYTHONPATH=$PYTHONPATH" >> "$MIR_APP_DIR/started.txt"
if [ -f "$MIR_APP_DIR/crash" ]; then echo "fake config error"; exit 2; fi
i=0
while [ $i -lt 300 ]; do sleep 0.2; i=$((i + 1)); done
"""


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
        self.env = os.environ | {"MIR_APP_DIR": folder.as_posix(), "MIR_START_WAIT": "2",
                                 "PATH": bin_dir + os.pathsep + os.environ.get("PATH", "")}

    def sh(self, *args: str) -> subprocess.CompletedProcess:
        # output goes to a file: a pipe would stay open as long as the background server holds it
        out = self.dir / "call.out"
        with out.open("wb") as handle:
            done = subprocess.run([SH, *args], env=self.env, stdout=handle, stderr=subprocess.STDOUT, timeout=60)
        done.stdout = out.read_text(encoding="utf-8", errors="replace")
        return done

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
    app.stop()


@needs_sh
def test_post_restart_starts_once_and_returns_quickly(fake_app):
    began = time.monotonic()
    first = fake_app.sh((fake_app.dir / "post-restart.sh").as_posix())
    assert first.returncode == 0, first.stdout
    assert time.monotonic() - began < 15
    second = fake_app.sh((fake_app.dir / "post-restart.sh").as_posix())
    third = fake_app.sh((fake_app.dir / "run.sh").as_posix())
    assert (second.returncode, third.returncode) == (0, 0), second.stdout + third.stdout
    assert "已經在執行" in third.stdout
    assert len(fake_app.starts()) == 1
    assert "-m mir api --host 0.0.0.0 --port 8000" in fake_app.starts()[0]
    assert "/src" in fake_app.starts()[0]
    assert "start" in fake_app.log()


@needs_sh
def test_stale_pid_file_does_not_block_a_start(fake_app):
    """After a reboot the pid file is left over; the number may belong to nothing or to another program."""
    (fake_app.dir / "server.pid").write_text("999999\n", encoding="utf-8")
    done = fake_app.sh((fake_app.dir / "post-restart.sh").as_posix())
    assert done.returncode == 0, done.stdout
    assert len(fake_app.starts()) == 1
    assert (fake_app.dir / "server.pid").read_text(encoding="utf-8").strip() != "999999"


@needs_sh
def test_post_restart_reports_a_server_that_died(fake_app):
    (fake_app.dir / "crash").write_text("", encoding="utf-8")
    done = fake_app.sh((fake_app.dir / "post-restart.sh").as_posix())
    assert done.returncode == 1
    assert "沒有啟動" in done.stdout and "fake config error" in done.stdout


@needs_sh
@pytest.mark.parametrize("missing", [".env", ".venv/bin/python"])
def test_run_sh_fails_loudly(fake_app, missing):
    (fake_app.dir / missing).unlink()
    done = fake_app.sh((fake_app.dir / "run.sh").as_posix())
    assert done.returncode != 0 and Path(missing).name in done.stdout
    assert fake_app.starts() == []
