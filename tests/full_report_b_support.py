"""Full report, part B: builders shared by the test_full_report_b*.py files. Not a test module.

Everything is made in the test: a temporary SQLite file, a fake web (httpx.MockTransport inside a real
PoliteFetcher, with a fake resolver and a fake clock), tiny PDFs, and MIR_PDF_DIR pointing into tmp_path.
New modules and functions (mir.fullreport, load_fullreport_settings, ...) are imported inside the helpers, so a
missing one fails the test that needs it and not the whole file.
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
from pathlib import Path
from urllib.parse import urlsplit

import httpx
import pytest
from sqlalchemy.orm import Session

from mir import db
from tests.test_extract import SETTINGS as EXTRACT_SETTINGS
from tests.test_extract import fetcher_for
from tests.upload_support import make_pdf

RUN_ID = "fr1"
ACCESS_VALUES = ("free", "form_required", "paid", "failed", "unknown")

# What a failed attempt is called in reports.report_error (the contract's list, in the words the client reads)
WHY_ROBOTS = "robots.txt"
WHY_TOO_LARGE = "檔案太大"
WHY_NOT_PDF = "連結不是 PDF"
WHY_UNREADABLE = "PDF 無法讀取"
WHY_TOO_MANY_PAGES = "頁數超過上限"
WHY_TIMEOUT = "逾時"
WHY_INTERNAL = "內部位址"
WHY_NO_TEXT = "沒有可讀文字"
EVIDENCE_RESTRICTED_LIST = "付費網站清單"
EVIDENCE_NO_LINK = "沒有找到下載連結"
EVIDENCE_FAILED_PREFIX = "取得失敗："
EVIDENCE_FREE_PREFIX = "下載成功："

FULLREPORT_TOML = """\
max_connections_per_report = 3
link_words = ["download", "get your copy", "white paper", "whitepaper", "e-book", "ebook", "下載", "白皮書"]
relevance_levels = ["高", "中"]
min_pdf_text_chars = 200

[form_signals]
Marketo = ["mktoform", "munchkin"]
HubSpot = ["hsforms", "hbspt.forms"]
Pardot = ["pardot"]
Eloqua = ["elqform", "eloqua"]
"""

PAGE = "https://vendor.example/news/ot-white-paper"
PDF_URL = "https://vendor.example/files/ot-white-paper.pdf"
LANDING = "https://vendor.example/resources/ot-white-paper"

WEB_MARK = "ZQXWEBONLYMARK"
PDF_MARK = "ZQXPDFONLYMARK"
WEB_TEXT = ("This page introduces our new white paper about industrial network security for factories. " * 5
            + WEB_MARK)
PDF_SENTENCE = ("Industrial Ethernet adoption keeps growing across factories and utilities worldwide, "
                "and managed switches are the largest product group in the market. ")


# ---------- settings ----------

def fr_settings(folder: Path, **changes):
    """FullReportSettings read from a toml written into `folder` (the contract's defaults), then changed."""
    from mir.settings import load_fullreport_settings

    path = Path(folder) / "fullreport-test.toml"
    path.write_text(FULLREPORT_TOML, encoding="utf-8")
    settings = load_fullreport_settings(path)
    return dataclasses.replace(settings, **changes) if changes else settings


@pytest.fixture
def frs(tmp_path):
    return fr_settings(tmp_path)


@pytest.fixture
def pdf_dir(tmp_path, monkeypatch) -> Path:
    """MIR_PDF_DIR for this test: a folder that does not exist yet, inside tmp_path."""
    folder = tmp_path / "store" / "pdfs"
    monkeypatch.setenv("MIR_PDF_DIR", str(folder))
    return folder


def stored_files(folder: Path) -> list[str]:
    """Names of every file under the PDF folder (empty when the folder was never made)."""
    return sorted(p.name for p in folder.rglob("*") if p.is_file()) if folder.exists() else []


# ---------- PDFs ----------

def pdf_bytes(tag: str = "A", *, pages: int = 1, **kw) -> bytes:
    """A small valid PDF with well over 200 characters of text; the bytes differ for each tag. It starts with words
    of the title add_report gives a report, so the step takes it for that report."""
    return make_pdf(pages=pages, text="OT security outlook. " + PDF_SENTENCE * 2 + f"{PDF_MARK} variant {tag}", **kw)


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


# ---------- fake web ----------

class Web:
    """Maps URL -> answer and records every request. An answer is an httpx.Response, an exception to raise,
    or a function returning a new Response (use page(), pdf(), status(), redirect())."""

    def __init__(self, routes: dict | None = None, robots: dict | None = None):
        self.routes, self.robots, self.requests = dict(routes or {}), robots or {}, []

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if request.url.path == "/robots.txt":
            rules = self.robots.get(request.url.host)
            return httpx.Response(404) if rules is None else httpx.Response(200, text=rules)
        route = self.routes.get(str(request.url))
        if route is None:
            return httpx.Response(404)
        if isinstance(route, Exception):
            raise route
        return route() if callable(route) else route

    def fetched(self) -> list[str]:
        """Every requested URL except robots.txt, in order."""
        return [str(r.url) for r in self.requests if r.url.path != "/robots.txt"]

    def methods(self) -> set[str]:
        return {r.method for r in self.requests}

    def hosts(self) -> set[str]:
        return {r.url.host for r in self.requests}


def page(html: str):
    return lambda: httpx.Response(200, text=html, headers={"content-type": "text/html; charset=utf-8"})


def pdf(data: bytes, content_type: str = "application/pdf"):
    return lambda: httpx.Response(200, content=data, headers={"content-type": content_type})


def status(code: int):
    return lambda: httpx.Response(code)


def redirect(to: str, code: int = 302):
    return lambda: httpx.Response(code, headers={"location": to})


def article(body: str = "", title: str = "OT security white paper") -> str:
    """An HTML page with enough article text for the extract step, plus `body` (links, forms, buttons)."""
    text = "Industrial Ethernet adoption keeps growing across factories and utilities. " * 5
    return (f"<html><head><title>{title}</title></head><body><article><h1>{title}</h1>"
            f"<p>{text}</p><p>{text}</p>{body}</article></body></html>")


def fetcher(web: Web, **extract_changes):
    """A real PoliteFetcher on the fake web (no sleeping, no DNS). extract_changes: ExtractSettings fields."""
    settings = dataclasses.replace(EXTRACT_SETTINGS, **extract_changes) if extract_changes else EXTRACT_SETTINGS
    return fetcher_for(web, settings=settings)


# ---------- database ----------

def make_engine(tmp_path: Path):
    return db.init_db(db.get_engine(f"sqlite:///{(tmp_path / 'frb.db').as_posix()}"))


def link(url: str = PDF_URL, kind: str = "pdf", text: str = "Download the white paper") -> dict:
    return {"url": url, "text": text, "kind": kind}


def form(signals=("Marketo",), fields=(), cta=("Get Your Copy Now",)) -> dict:
    return {"signals": list(signals), "fields": list(fields), "cta": list(cta)}


def add_report(engine, url: str = PAGE, *, links=(), form_fields: dict | None = None, relevance: str | None = "高",
               content_type: str | None = "full_report", **fields) -> int:
    """A report as the extract and relevance steps leave it. links=None = extracted before part B (NULL)."""
    base = dict(url=url, final_url=url, title="OT security white paper",
                source_domain=(urlsplit(url).hostname or "").removeprefix("www."), source_type="tavily",
                keyword_id="MT-01", topic_ids="MT-01", snippet="search snippet", extract_status="ok",
                extracted_text=WEB_TEXT, relevance_level=relevance, content_type=content_type, status="new",
                report_links=None if links is None else json.dumps(list(links)),
                form_fields=None if form_fields is None else json.dumps(form_fields))
    base.update(fields)
    with Session(engine) as session, session.begin():
        report = db.Report(**base)
        session.add(report)
        session.flush()
        return report.id


def get(engine, rid: int) -> db.Report:
    with Session(engine, expire_on_commit=False) as session:
        return session.get(db.Report, rid)


def curate(engine, rid: int, **fields) -> None:
    """The client's own choice for a report (report_curation row)."""
    with Session(engine) as session, session.begin():
        session.add(db.ReportCuration(report_id=rid, **fields))


def curation_row(engine, rid: int) -> db.ReportCuration | None:
    with Session(engine, expire_on_commit=False) as session:
        return session.get(db.ReportCuration, rid)


def run(engine, web: Web, settings, *, fetch=None, **kw):
    """One run of the full-report step on the fake web."""
    from mir import fullreport

    return fullreport.run_fullreport(engine=engine, settings=settings, fetcher=fetch or fetcher(web),
                                     run_id=kw.pop("run_id", RUN_ID), **kw)


def rows(engine, step: str, run_id: str | None = RUN_ID) -> list:
    """Activity rows of one step, oldest first."""
    return [r for r in reversed(db.recent_activity(500, run_id=run_id, engine=engine)) if r.step == step]
