"""Full report, part C: builders shared by the test_full_report_c*.py files. Not a test module.

Everything is made in the test: a temporary SQLite file behind a logged-in TestClient, tiny PDFs, MIR_PDF_DIR
inside tmp_path, a recorder in place of the child process. No network, no AI, no real data.
"""

from __future__ import annotations

import sqlite3
import subprocess
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from mir import db
from tests import test_summarize as ts
from tests.test_curate_api import CSRF, add_report
from tests.upload_support import Recorder, make_pdf

LIST_URL = "/api/curation/reports"
REPORTS_URL = "/api/reports"
LISTS = (LIST_URL, REPORTS_URL)
UPLOAD_ROUTE = "/api/reports/{report_id}/report-pdf"

WEB_MARK = "ZQXWEBONLYMARK"
PDF_MARK = "ZQXPDFONLYMARK"
NAME_MARK = "ZQXNAMEMARK"
PROP_MARK = "ZQXPROPMARK"
WEB_TEXT = ("This page introduces our new white paper on industrial Ethernet switches. Fill in the form to get "
            f"your copy. {WEB_MARK} ") * 4
FILLER = "Managed switches, routers and gateways are discussed chapter by chapter without further figures. "
# the figures the fake AI answer cites (tests.test_summarize.output) are in SOURCE, so the number check passes
PDF_BODY = f"{ts.SOURCE} {PDF_MARK} " + FILLER * 3

# reports columns an accepted upload writes (contract section 4, step 7); every other column stays as it was
ACCEPT_COLUMNS = {"pdf_sha256", "pdf_bytes", "pdf_pages", "pdf_source", "pdf_url", "pdf_fetched_at", "report_text",
                  "report_error", "report_upload_status", "report_processing_started_at"}
# what "the summary" is: never touched by the route, replaced only by a successful processing
SUMMARY_COLUMNS = ("status", "summary", "key_points", "cited_numbers", "readers", "primary_reader", "summary_basis",
                   "summary_check", "summary_check_note", "report_text_used_chars")
TABLES = ("reports", "report_curation", "curation_history")


# ---------- time ----------

def utcnow() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


def hours_ago(hours: float) -> datetime:
    return utcnow() - timedelta(hours=hours)


# ---------- PDFs ----------

def good_pdf(tag: str = "A", *, pages: int = 1, **kw) -> bytes:
    """A small valid PDF with the cited figures and well over 200 characters of text; bytes differ per tag."""
    return make_pdf(pages=pages, text=PDF_BODY + f"variant {tag}", **kw)


def sha_of(data: bytes) -> str:
    import hashlib

    return hashlib.sha256(data).hexdigest()


def put_on_disk(folder: Path, data: bytes) -> str:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{sha_of(data)}.pdf").write_bytes(data)
    return sha_of(data)


# ---------- reports ----------

def seed(client, rid: int = 1, **fields) -> None:
    """A summarized, relevant Full Report that asks for personal data and has no PDF yet (= waiting for download)."""
    base = dict(content_type="full_report", report_access="form_required", extracted_text=WEB_TEXT,
                access_evidence=f"表單（Marketo）；按鈕「Get Your Copy Now」；https://example.com/r{rid}")
    base.update(fields)
    add_report(client, rid, **base)


def saved_pdf_fields(folder: Path, data: bytes, *, source: str = "download", **fields) -> dict:
    """Columns of a report whose PDF is saved (the file is written into `folder`)."""
    base = dict(pdf_sha256=put_on_disk(folder, data), pdf_bytes=len(data), pdf_pages=1, pdf_source=source,
                pdf_url="https://example.com/files/report.pdf" if source == "download" else None,
                pdf_fetched_at=datetime(2026, 12, 14, 3, 0), report_text=PDF_BODY)
    base.update(fields)
    return base


def set_report(client, rid: int, **fields) -> None:
    with Session(client.app.state.engine) as session, session.begin():
        report = session.get(db.Report, rid)
        for name, value in fields.items():
            setattr(report, name, value)


def set_curation(client, rid: int, **fields) -> None:
    """Write the client's row directly (state that the API would refuse to set in one step, or old data)."""
    with Session(client.app.state.engine) as session, session.begin():
        row = session.get(db.ReportCuration, rid)
        if row is None:
            row = db.ReportCuration(report_id=rid)
            session.add(row)
        for name, value in fields.items():
            setattr(row, name, value)


def get_report(client, rid: int) -> db.Report:
    with Session(client.app.state.engine, expire_on_commit=False) as session:
        return session.get(db.Report, rid)


def curation_row(client, rid: int) -> db.ReportCuration | None:
    with Session(client.app.state.engine, expire_on_commit=False) as session:
        return session.get(db.ReportCuration, rid)


def report_count(client) -> int:
    with Session(client.app.state.engine) as session:
        return len(list(session.scalars(select(db.Report.id))))


# ---------- raw snapshots (independent of the ORM) ----------

def report_row(path: Path, rid: int) -> dict:
    """One reports row as {column: value}, read with sqlite3 so every column is seen."""
    con = sqlite3.connect(path)
    con.row_factory = sqlite3.Row
    try:
        row = con.execute("SELECT * FROM reports WHERE id = ?", (rid,)).fetchone()
        return dict(row) if row is not None else {}
    finally:
        con.close()


def tables(path: Path) -> dict:
    """Every row of the three tables an upload or a curation write could touch."""
    con = sqlite3.connect(path)
    try:
        return {t: con.execute(f"SELECT * FROM {t} ORDER BY 1").fetchall() for t in TABLES}
    finally:
        con.close()


def changed_columns(before: dict, after: dict) -> set[str]:
    return {name for name in after if before.get(name) != after[name]}


# ---------- API ----------

def detail(client, rid: int = 1) -> dict:
    r = client.get(f"/api/reports/{rid}")
    assert r.status_code == 200, r.text
    return r.json()


def listed(client, url: str = LIST_URL, **params) -> dict:
    """The whole answer of one list (hidden reports are shown unless a test asks otherwise)."""
    query = {"page_size": 100, **params}
    r = client.get(url, params=query)
    assert r.status_code == 200, r.text
    return r.json()


def items_by_id(client, url: str = LIST_URL, **params) -> dict[int, dict]:
    return {item["id"]: item for item in listed(client, url, **params)["items"]}


def pending_ids(client, url: str = LIST_URL, **params) -> list[int]:
    return sorted(item["id"] for item in listed(client, url, download="pending", **params)["items"])


def classify(client, body: dict, rid: int | str = 1):
    return client.put(f"/api/reports/{rid}/classification", json=body, headers=CSRF)


def decide(client, value: str, rid: int = 1):
    return client.put(f"/api/reports/{rid}/decision", json={"decision": value}, headers=CSRF)


def state(client, rid: int = 1) -> dict:
    r = client.get(f"/api/reports/{rid}/curation")
    assert r.status_code == 200, r.text
    return r.json()["curation"]


def upload_pdf(client, rid: int | str = 1, data: bytes | None = None, filename: str = "report.pdf", *,
               headers=CSRF, field: str = "file"):
    """POST /api/reports/{id}/report-pdf as the browser does: multipart, one part named `file`."""
    files = {field: (filename, good_pdf() if data is None else data, "application/pdf")}
    return client.post(f"/api/reports/{rid}/report-pdf", files=files, headers=headers)


def assert_error(r, status: int, code: str) -> dict:
    assert r.status_code == status, f"{r.status_code} {r.text[:300]}"
    body = r.json()
    assert body["code"] == code and isinstance(body["detail"], str) and body["detail"].strip(), body
    return body


def activity_rows(client) -> list:
    """Every activity row, oldest first."""
    return list(reversed(db.recent_activity(1000, engine=client.app.state.engine)))


def activity_text(client) -> str:
    """Every column of every activity row as one string (to prove nothing secret is in it)."""
    return "\n".join(" | ".join(str(getattr(r, c.name)) for c in r.__table__.columns) for r in activity_rows(client))


def rows_about(client, rid: int) -> list:
    return [r for r in activity_rows(client) if f"report_id={rid}" in (r.reason or "")]


# ---------- fixtures ----------

@pytest.fixture(autouse=True)
def no_real_child(monkeypatch, tmp_path):
    """No test may start `python -m mir ...` for real: a child process would work on its own, outside the test.
    Also: no AI key in the environment (a child would inherit it) and the PDF folder always inside tmp_path
    (the pdf_dir fixture of part B names the same folder)."""
    monkeypatch.setenv("ANTHROPIC_API_KEY", "")
    monkeypatch.setenv("MIR_PDF_DIR", str(tmp_path / "store" / "pdfs"))
    real = subprocess.Popen

    def guarded(args, *a, **kw):
        if isinstance(args, (list, tuple)) and "mir" in [str(x) for x in args]:
            raise AssertionError(f"a test tried to start a real child process: {list(args)}")
        return real(args, *a, **kw)
    monkeypatch.setattr(subprocess, "Popen", guarded)


@pytest.fixture
def client(make_client):
    """A logged-in client whose two background runners only record the report ids they were given."""
    c = make_client()
    c.app.state.report_pdf_runner = Recorder()
    c.app.state.upload_runner = Recorder()
    return c
