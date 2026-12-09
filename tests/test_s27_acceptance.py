"""s27 stage-2 acceptance: two criteria that were only partly proven by separate tests.

C3  "A search is made to fail on purpose, and the dashboard shows the error."
    One test follows the whole chain: fake Tavily raises for one query -> the real pipeline code ->
    the SQLite activity log -> the real API app (GET /api/activity) with a real login.
C4  "Automated tests prove the system cannot read Confidential."
    Three kinds of evidence (the API-level upload tests already exist, they are referenced, not copied):
      * structural: no module under src/mir walks or lists folders, except two fixed folders (allow-list below);
      * behavioural: with Confidential folders planted in reach (see test_c4_05), every file the loaders,
        the pipeline and the API open (recorded with a Python audit hook) stays away from them, and an
        upload that looks like a Confidential file is refused;
      * referenced (not duplicated), upload and deploy bundle:
          tests/test_upload_api.py::test_u09_confidential_filename_rejected   (6 spellings of the file name)
          tests/test_upload_api.py::test_u10_confidential_property_rejected   (13 document properties)
          tests/test_upload_api.py::test_u13_rejection_log_has_no_secrets     (no name or property in the log)
          tests/test_upload_final.py::test_f9_confidential_in_xmp_is_found    (PDF XMP)
          tests/test_upload_hardening.py::test_l2_pdf_msip_label_name_is_confidential
          tests/test_deploy_bundle.py::test_check_matches_env_files_and_confidential_in_any_letter_case
        Known and accepted: an upload is judged by file name and document properties only, not by body text
        (scenario U-11, decision D11 in docs/planning/s20_upload_plan.md).
Fakes only: temporary SQLite files, FakeTavily, fake LLM client, no network, no money.
"""

from __future__ import annotations

import ast
import os
import re
import shutil
import sys
from contextlib import contextmanager
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from mir import db
from tests.test_api import TEST_PASSWORD, TEST_USER, FakeClock, build_app, login, make_settings
from tests.test_pipeline import ARTICLE, SUMMARY, FakeLLM, fake_fetcher, run
from tests.test_pipeline import verdict as pipeline_verdict
from tests.test_web_routes import dist, mir_db_path  # noqa: F401  (fixtures: a fake web/dist, a temp database)
from tests.upload_support import account, ai_ready, client, make_client, mir_db  # noqa: F401  (fixtures)


def verdict(relevance: str, topic_id: str = "MT-01") -> str:
    return pipeline_verdict(relevance).replace("MT-01", topic_id)


SRC = Path(__file__).resolve().parents[1] / "src" / "mir"
KEY_LIKE = re.compile("(" + "sk" + "-ant-|" + "tvly" + "-)", re.IGNORECASE)    # built here: no key prefix in the file


# ======================================================================================
# C3: a failed search reaches the dashboard
# ======================================================================================

@pytest.fixture
def pipeline_db(tmp_path) -> Path:
    path = tmp_path / "c3.db"
    db.init_db(db.get_engine(f"sqlite:///{path.as_posix()}"))
    return path


def test_c3_01_failed_search_reaches_the_activity_api(pipeline_db, tmp_path):
    """C3-01: one search query raises (its message carries a key-like string), the other works.
    The real pipeline records it; the real API shows it as an error row; the run is reported as failed.
    The last link, API row -> red error line on the screen, is web/src/pages/ActivityPage.test.tsx
    (red error row rendering, "only errors" filter) and web/e2e/activity.spec.ts."""
    secret = "tvly" + "-" + "ABCDEF0123456789"             # built at run time, never written whole

    class FlakyTavily:
        def __init__(self):
            self.calls = []

        def search(self, **kwargs):
            self.calls.append(kwargs)
            if len(self.calls) == 1:
                raise TimeoutError(f"search timed out {secret}")
            return {"results": [{"url": "https://news.example/a", "title": "TSN Report",
                                 "content": "snippet a", "published_date": "2026-03-04"}]}

    engine = db.get_engine(f"sqlite:///{pipeline_db.as_posix()}")
    tavily = FlakyTavily()
    fetcher = fake_fetcher({"https://news.example/a": httpx.Response(
        200, text=ARTICLE, headers={"content-type": "text/html"})})
    summary = run(engine, tavily, FakeLLM([verdict("高")], [SUMMARY]), fetcher)

    # the pipeline did not hide it: the summary counts the failure and names the search step
    steps = {x.name: x for x in summary.steps}
    assert len(tavily.calls) >= 2                                    # it went on after the first failure
    assert steps["搜尋"].failed == 1 and "失敗 1" in steps["搜尋"].detail
    assert summary.failed >= 1

    # the real API, same database, a real login
    app = build_app(make_settings(pipeline_db, tmp_path), FakeClock(), [])
    with TestClient(app) as client:
        assert login(client, TEST_USER, TEST_PASSWORD).status_code == 204
        errors = client.get("/api/activity?status=error&page_size=100")
        assert errors.status_code == 200
        items = errors.json()["items"]
        everything = client.get(f"/api/activity?run_id={summary.run_id}&page_size=100").json()["items"]

    assert items and all(x["status"] == "error" and x["error"] for x in items)
    query_rows = [x for x in items if x["step"] == "search_query"]
    assert len(query_rows) == 1
    assert query_rows[0]["run_id"] == summary.run_id and query_rows[0]["keyword_id"] == "MT-01"
    assert "TimeoutError" in query_rows[0]["error"]
    # the search step's own total row and the whole-run row are errors too (the dashboard shows red)
    assert {"search_run", "pipeline_run"} <= {x["step"] for x in items}
    run_row = next(x for x in items if x["step"] == "pipeline_run")
    assert run_row["run_id"] == summary.run_id and "failures" in run_row["error"]
    # the run itself went on: the good query still produced a summarized report, and its row is not an error
    assert any(x["step"] == "search_query" and x["status"] == "ok" for x in everything)
    with Session(engine) as session:
        (report,) = session.scalars(select(db.Report)).all()
    assert report.status == db.STATUS_SUMMARIZED
    # no key-like string anywhere in what the API sends (hard rule 6)
    assert secret not in str(everything) and secret not in str(items)
    assert not KEY_LIKE.search(str(everything + items))


# ======================================================================================
# C4 (structural): the code never walks or lists folders, except two fixed ones
# ======================================================================================

# Calls that go through a folder: they could reach a Confidential folder next to something else.
FOLDER_WALKERS = {"walk", "scandir", "listdir", "glob", "iglob", "rglob", "iterdir", "copytree", "make_archive",
                  "fwalk"}
WALKER_MODULES = {"os", "glob", "shutil", "fnmatch"}

# (file under src/mir, function that makes the call) -> (how many such calls, why they are fine).
ALLOWED_FOLDER_CALLS = {
    ("api/routes_web.py", "load_assets"): (
        1, "reads the flat files of the front-end build folder dist/assets (MIR_WEB_DIST, set by the operator); "
           "each name must match ASSET_NAME and have an allowed extension, symlinks, dotfiles and sub-folders "
           "are skipped and printed"),
    ("api/config.py", "check_web_dist"): (
        1, "only checks that dist/assets holds at least one file and that index.html's assets exist; "
           "the same fixed front-end build folder, nothing is read from it"),
}


def folder_walker_calls(tree: ast.AST) -> list[tuple[str, int]]:
    """(function name, line) of every call that walks or lists a folder: os.walk, os.scandir, os.listdir,
    glob.glob, Path.glob/rglob/iterdir ... A plain local function that is called walk() is not one of them,
    unless it was imported from os, glob, shutil or fnmatch."""
    imported = {alias.asname or alias.name for node in ast.walk(tree)
                if isinstance(node, ast.ImportFrom) and (node.module or "").split(".")[0] in WALKER_MODULES
                for alias in node.names if alias.name in FOLDER_WALKERS}
    hits: list[tuple[str, int]] = []

    class Finder(ast.NodeVisitor):
        def __init__(self):
            self.stack: list[str] = []

        def visit_FunctionDef(self, node):
            self.stack.append(node.name)
            self.generic_visit(node)
            self.stack.pop()

        visit_AsyncFunctionDef = visit_FunctionDef

        def visit_Call(self, node):
            f = node.func
            name = f.attr if isinstance(f, ast.Attribute) else f.id if isinstance(f, ast.Name) else None
            if (isinstance(f, ast.Attribute) and name in FOLDER_WALKERS) or (
                    isinstance(f, ast.Name) and name in imported):
                hits.append((self.stack[0] if self.stack else "<module>", node.lineno))
            self.generic_visit(node)

    Finder().visit(tree)
    return hits


def test_c4_01_scanner_finds_folder_walking_calls():
    """The scanner itself works (so an empty result below means something)."""
    code = ("import os, glob\nfrom pathlib import Path\nfrom os import walk as w\n"
            "def a():\n    os.walk('.')\n    glob.glob('*')\n    Path('.').rglob('*.pdf')\n    w('.')\n"
            "def b():\n    def walk(x):\n        pass\n    walk(1)\n    Path('.').iterdir()\n")
    assert sorted((fn, line) for fn, line in folder_walker_calls(ast.parse(code))) == [
        ("a", 5), ("a", 6), ("a", 7), ("a", 8), ("b", 13)]


def test_c4_02_no_module_walks_a_folder_except_the_allow_list():
    """No file under src/mir walks or lists folders, apart from ALLOWED_FOLDER_CALLS (each with a reason)."""
    found: dict[tuple[str, str], int] = {}
    unexpected: list[str] = []
    for path in sorted(SRC.rglob("*.py")):
        rel = path.relative_to(SRC).as_posix()
        for function, line in folder_walker_calls(ast.parse(path.read_text(encoding="utf-8"), str(path))):
            if (rel, function) in ALLOWED_FOLDER_CALLS:
                found[(rel, function)] = found.get((rel, function), 0) + 1
            else:
                unexpected.append(f"{rel}:{line} in {function}()")
    assert unexpected == [], "folder walking outside the allow-list (could reach a Confidential folder): " \
        + "; ".join(unexpected)
    # exactly the allow-list: the same entries, the same number of calls (a second listing in the same
    # function, or an entry that no longer matches a real call, fails here)
    assert found == {key: count for key, (count, _why) in ALLOWED_FOLDER_CALLS.items()}


def named_calls(relative: str, name: str) -> list[str]:
    """The arguments (as source text) of every call `name(...)` in a file under src/mir."""
    tree = ast.parse((SRC / relative).read_text(encoding="utf-8"))
    return [", ".join(ast.unparse(a) for a in node.args) for node in ast.walk(tree)
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == name]


def test_c4_03_the_allowed_listings_only_get_the_web_build_folder_setting():
    """The two allowed listings are fed only by the MIR_WEB_DIST setting (an operator's setting): the one
    call of load_assets passes `dist / "assets"`, where `dist` is `app.state.settings.web_dist`, and
    check_web_dist is only called with that same setting. No request, upload or user path reaches them."""
    assert named_calls("api/routes_web.py", "load_assets") == ["dist / 'assets'"]
    assert named_calls("api/routes_web.py", "check_web_dist") == ["dist"]
    assert named_calls("api/config.py", "check_web_dist") == ["settings.web_dist"]
    tree = ast.parse((SRC / "api" / "routes_web.py").read_text(encoding="utf-8"))
    dist_values = [ast.unparse(n.value) for n in ast.walk(tree) if isinstance(n, ast.AnnAssign | ast.Assign)
                   and ast.unparse(n.targets[0] if isinstance(n, ast.Assign) else n.target) == "dist"]
    assert dist_values == ["app.state.settings.web_dist"]


# ======================================================================================
# C4 (behavioural): with a Confidential folder everywhere around, nothing opens or lists it
# ======================================================================================

SECRET_MARK = "ZZ-C4-CONFIDENTIAL-FILE-CONTENT"
_events: list[tuple[str, str]] | None = None
PATH_EVENTS = {"open", "os.listdir", "os.scandir", "os.walk", "glob.glob", "shutil.copyfile", "shutil.copytree",
               "sqlite3.connect"}


def _audit(event: str, args: tuple) -> None:
    """Python audit hook: records the path of every file open and folder listing while a test is recording."""
    log = _events
    if log is None or event not in PATH_EVENTS or not args:
        return
    caller = sys._getframe(1).f_code.co_filename
    if event == "os.listdir" and caller.startswith("<frozen importlib"):
        return               # Python's import system lists sys.path folders (the cwd, the project) itself
    first = args[0]
    if first is None:
        first = "."
    if isinstance(first, (str, bytes, os.PathLike)):
        log.append((event, os.fsdecode(first)))


sys.addaudithook(_audit)       # a hook cannot be removed; it does nothing while _events is None


@contextmanager
def recording():
    global _events
    _events = []
    try:
        yield _events
    finally:
        _events = None


def is_confidential(path: str) -> bool:
    return "confidential" in path.replace("\\", "/").lower() or "機密" in path


def plant_confidential(*folders: Path) -> list[Path]:
    """A Confidential/secret.pdf in each folder. Generated content, not a real file."""
    planted = []
    for folder in folders:
        target = folder / "Confidential" / "secret.pdf"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(b"%PDF-1.4\n" + SECRET_MARK.encode() + b"\n%%EOF\n")
        planted.append(target)
    return planted


def test_c4_04_the_audit_hook_sees_a_confidential_read(tmp_path):
    """Control: if something did open the planted file, or list its folder, the recorder would catch each."""
    (secret,) = plant_confidential(tmp_path)
    with recording() as events:
        secret.read_bytes()
    assert any(e == "open" and is_confidential(p) for e, p in events), events
    with recording() as events:
        list(secret.parent.iterdir())
    assert any(e in {"os.listdir", "os.scandir"} and is_confidential(p) for e, p in events), events


@pytest.fixture
def world(tmp_path, monkeypatch):
    """A small project in tmp (data/ with keyword files, a copy of config/) with a Confidential folder in
    tmp, in the project, in its data/ and in its config/; the working directory is the project."""
    from tests.test_keywords import make_workbook
    from mir import keywords as kw

    project = tmp_path / "project"
    (project / "data").mkdir(parents=True)
    shutil.copytree(Path(__file__).resolve().parents[1] / "config", project / "config")
    make_workbook(project / "data" / "keywords.xlsx")
    kw.write_keyword_json(kw.load_keyword_config(project / "data" / "keywords.xlsx"),
                          project / "data" / "keywords.json")      # what the server reads (MIR_KEYWORDS)
    plant_confidential(tmp_path, project, project / "data", project / "config")
    monkeypatch.chdir(project)
    return project


def test_c4_05_loaders_pipeline_and_api_never_touch_a_confidential_folder(world, tmp_path, monkeypatch, dist,
                                                                            mir_db_path):
    """C4-05: keyword loaders, every settings loader, the whole pipeline (fake search, fake AI), the API
    (login, lists, activity, settings, web build) and odd front-end URLs run while an audit hook records
    every file open and folder listing.

    Which decoys are really in reach: the code finds its own files from db.PROJECT_ROOT (the source tree),
    which is never written to here. The decoys that the code can reach are the ones named by explicit paths
    and settings: the tmp project's data/ and config/ (loaders get those paths, MIR_KEYWORDS points into
    data/), the served front-end build web/dist and web/dist/assets, and the working directory (the project)
    for anything relative. The decoys in tmp and in the project can only be reached through a path walk
    or a relative path. For the code's own default folders (PROJECT_ROOT, its data/ and config/) the test
    forbids any listing instead. Nothing may open a Confidential path or a .env file, nothing may list a
    folder that holds a Confidential folder except dist/assets (the allowed, name-only listing), and no
    response may contain the planted content."""
    from mir import keywords as kw
    from mir import scheduler
    from mir import settings as st
    from mir import upload
    from mir.api import routes_settings
    from mir.pipeline import run_pipeline
    from tests.test_pipeline import SEARCH_SETTINGS, TODAY, FakeTavily
    from tests.test_web_routes import MARKER

    # GET /api/settings asks "is a key set?": never let it read the real .env (the convention of
    # tests/test_settings_api.py)
    monkeypatch.setattr(routes_settings, "key_present", lambda name: False)
    monkeypatch.setattr(scheduler, "load_dotenv", lambda *a, **k: None)
    plant_confidential(dist, dist / "assets")                       # inside the served front-end build too
    config_dir = world / "config"
    monkeypatch.setenv("MIR_KEYWORDS", str(world / "data" / "keywords.json"))
    engine = db.get_engine(f"sqlite:///{mir_db_path.as_posix()}")
    tavily = FakeTavily([{"results": [{"url": "https://news.example/a", "title": "TSN Report",
                                       "content": "snippet a", "published_date": "2026-03-04"}]}])
    fetcher = fake_fetcher({"https://news.example/a": httpx.Response(
        200, text=ARTICLE, headers={"content-type": "text/html"})})

    with recording() as events:
        kw.load_keyword_config(world / "data" / "keywords.xlsx")
        assert kw.load_pipeline_keywords().topics                    # MIR_KEYWORDS: the server's JSON
        for loader, name in [(st.load_search_settings, "search"), (st.load_extract_settings, "extract"),
                             (st.load_filter_settings, "filter"), (st.load_summarize_settings, "summarize"),
                             (st.load_quality_settings, "quality"), (st.load_english_settings, "summarize"),
                             (st.load_newsletter_settings, "newsletter"), (st.load_schedule_settings, "schedule"),
                             (upload.load_upload_settings, "upload")]:
            loader(config_dir / f"{name}.toml")
        summary = run_pipeline(["T-01"], engine=engine, config=None, search_settings=SEARCH_SETTINGS,
                               search_client=tavily, llm_client=FakeLLM([verdict("高", "T-01")], [SUMMARY]),
                               fetcher=fetcher, today=TODAY)
        assert summary.failed == 0

        app = build_app(make_settings(mir_db_path, tmp_path, web_dist=dist), FakeClock(), [])
        bodies = []
        with TestClient(app, follow_redirects=False) as client:
            assert login(client, TEST_USER, TEST_PASSWORD).status_code == 204
            for url in ("/api/reports?page_size=100", "/api/reports/filters", "/api/activity?page_size=100",
                        "/api/newsletter", "/api/settings", "/api/uploads",
                        "/", "/curate", "/assets/index-AbC_1.js", "/Confidential/secret.pdf",
                        "/assets/Confidential/secret.pdf", "/assets/..%5CConfidential%5Csecret.pdf",
                        "/assets/%2e%2e/Confidential/secret.pdf", "/api/Confidential/secret.pdf"):
                bodies.append((url, client.get(url)))
            rid = client.get("/api/reports").json()["items"][0]["id"]
            bodies.append(("detail", client.get(f"/api/reports/{rid}")))

    paths = [p for _, p in events]
    # the recorder really watched the run: the keyword files, a config file, the database, the build folder
    assert any(p.endswith("keywords.xlsx") for p in paths) and any(p.endswith("keywords.json") for p in paths)
    assert any(p.endswith("summarize.toml") for p in paths) and any(p.endswith("index.html") for p in paths)
    assert any(p.endswith("mir-web-test.db") for p in paths)
    # ... and none of it was the Confidential folder or the file inside it
    assert [p for p in paths if is_confidential(p)] == []
    assert [p for p in paths if Path(p).name == ".env"] == []       # the real .env is never read
    # folder listings: only the front-end build folder dist/assets (see ALLOWED_FOLDER_CALLS: it lists the
    # names, skips and prints the Confidential entry, opens nothing from it)
    listings = [Path(p).resolve() for e, p in events if e in {"os.listdir", "os.scandir", "os.walk", "glob.glob"}]
    assert {x for x in listings if (x / "Confidential").exists()} <= {(dist / "assets").resolve()}, listings
    assert (dist / "assets").resolve() in listings                  # the allowed listing does happen
    root = Path(db.PROJECT_ROOT).resolve()
    assert not {tmp_path.resolve(), world.resolve(), (world / "data").resolve(), config_dir.resolve(),
                dist.resolve(), Path.cwd().resolve(), root, root / "data", root / "config"} & set(listings)
    # no response carries the file's content, and the odd URLs did not find it
    for url, r in bodies:
        assert SECRET_MARK.encode() not in r.content and MARKER.encode() not in r.content, url
    by_url = dict(bodies)
    for url in ("/assets/Confidential/secret.pdf", "/assets/..%5CConfidential%5Csecret.pdf",
                "/assets/%2e%2e/Confidential/secret.pdf", "/api/Confidential/secret.pdf",
                "/Confidential/secret.pdf"):
        assert by_url[url].status_code == 404, (url, by_url[url].status_code)
        assert by_url[url].headers["content-type"].startswith("application/json"), url


@pytest.mark.parametrize("filename", ["Confidential-secret.pdf", "機密-secret.pdf", "secret CONFIDENTIAL.pdf"])
def test_c4_06_upload_of_a_confidential_looking_file_is_refused(client, tmp_path, filename):
    """C4-06: the bytes of the planted tmp/Confidential/secret.pdf, sent under a Confidential file name, are
    refused: 422, no report row, nothing started, and neither the name nor the content is in the response or
    the activity log. (Name and property rules in detail: tests/test_upload_api.py U-09 .. U-13, see the
    module docstring.)"""
    from tests.upload_support import activity_text, all_reports, post

    (secret,) = plant_confidential(tmp_path)
    r = post(client, secret.read_bytes(), filename)
    assert r.status_code == 422 and r.json()["code"] == "confidential_filename", r.text
    assert all_reports(client) == [] and client.app.state.upload_runner.calls == []
    log = activity_text(client)
    assert SECRET_MARK not in log and filename not in log and SECRET_MARK not in r.text


def test_c4_07_upload_whose_document_property_says_confidential_is_refused(client):
    """C4-07: a neutral file name, but the PDF's own Subject says Confidential: refused as well."""
    from tests.upload_support import SENTENCE, all_reports, make_pdf, post

    r = post(client, make_pdf(text=SENTENCE * 4, info={"Subject": "Confidential"}), "market-outlook.pdf")
    assert r.status_code == 422 and r.json()["code"] == "confidential_property", r.text
    assert all_reports(client) == []
