"""Tests for mir.extract with httpx.MockTransport (no network) and generated PDFs."""

from datetime import date

import httpx
import pytest
from sqlalchemy.orm import Session

from mir import db, extract
from mir.extract import PoliteFetcher, extract_url, run_extract
from mir.settings import ExtractSettings

TODAY = date(2026, 11, 11)
UA = "MIR-Digest/0.1 (test)"

SETTINGS = ExtractSettings(
    user_agent=UA, robots_agent="MIR-Digest",
    restricted_domains=("gii.tw", "dataintelo.com"),
    min_interval_seconds=1.0, timeout_seconds=5, max_download_mb=1, min_text_chars=50,
)

BODY = "Industrial Ethernet adoption keeps growing across factories and utilities. " * 5
ARTICLE = f"""<html><head><title>TSN Report</title>
<meta property="og:site_name" content="Automation Weekly">
<meta property="article:published_time" content="2026-03-04">
</head><body><article><h1>TSN Report</h1><p>{BODY}</p><p>{BODY}</p></article></body></html>"""


def make_pdf(text: str, creation: str | None = "D:20260115000000Z") -> bytes:
    """Smallest valid one-page PDF with Helvetica text."""
    stream = f"BT /F1 12 Tf 20 700 Td ({text}) Tj ET".encode()
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R "
        b"/Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    if creation:
        objects.append(f"<< /Title (Market Study) /CreationDate ({creation}) >>".encode())
    out, offsets = bytearray(b"%PDF-1.4\n"), []
    for i, obj in enumerate(objects, start=1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n".encode() + obj + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
    out += b"".join(f"{o:010d} 00000 n \n".encode() for o in offsets)
    info = f" /Info {len(objects)} 0 R" if creation else ""
    out += f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R{info} >>\nstartxref\n{xref}\n%%EOF".encode()
    return bytes(out)


class Site:
    """Fake web: maps URL -> response; records every request."""

    def __init__(self, routes: dict, robots: dict | None = None):
        self.routes, self.robots, self.requests = routes, robots or {}, []

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        url = str(request.url)
        if url.endswith("/robots.txt"):
            value = self.robots.get(request.url.host)
            if value is None:
                return httpx.Response(404)
            return value if isinstance(value, httpx.Response) else httpx.Response(200, text=value)
        route = self.routes.get(url)
        if route is None:
            return httpx.Response(404)
        if isinstance(route, Exception):
            raise route
        return route


class FakeClock:
    def __init__(self):
        self.now, self.slept = 0.0, []

    def clock(self):
        return self.now

    def sleep(self, seconds):
        self.slept.append(seconds)
        self.now += seconds


PUBLIC_IP = "93.184.216.34"
INTERNAL = {"localhost": "127.0.0.1", "metadata.internal": "169.254.169.254",
            "intranet.corp": "10.0.0.5", "v6local.test": "::1", "nas.lan": "192.168.1.20"}


def fake_resolver(host, port, **_):
    """No real DNS in tests: listed hosts are internal, everything else public."""
    ip = INTERNAL.get(host, host if host.replace(".", "").isdigit() else PUBLIC_IP)
    return [(None, None, None, "", (ip, port))]


def fetcher_for(site: Site, clock: FakeClock | None = None, settings=SETTINGS) -> PoliteFetcher:
    clock = clock or FakeClock()
    client = httpx.Client(transport=httpx.MockTransport(site.handler))
    return PoliteFetcher(settings, client, clock=clock.clock, sleep=clock.sleep, resolver=fake_resolver)


def html(text=ARTICLE):
    return httpx.Response(200, text=text, headers={"content-type": "text/html; charset=utf-8"})


# ---------- extract_url ----------

def test_html_page_text_publisher_date():
    site = Site({"https://news.com/a": html()})
    out = extract_url("https://news.com/a", fetcher_for(site), TODAY)
    assert out.status == "ok"
    assert "Industrial Ethernet adoption" in out.text
    assert out.publisher == "Automation Weekly"
    assert out.published_at == date(2026, 3, 4)
    assert out.final_url == "https://news.com/a"


def test_full_text_not_truncated():
    long_body = "<p>" + ("Factory networks need segmentation. " * 4000) + "</p>"
    site = Site({"https://news.com/long": html(f"<html><body><article>{long_body}</article></body></html>")})
    settings = ExtractSettings(**{**SETTINGS.__dict__, "max_download_mb": 5})
    out = extract_url("https://news.com/long", fetcher_for(site, settings=settings), TODAY)
    assert out.status == "ok" and len(out.text) > 100_000


def test_publisher_falls_back_to_domain_and_date_unknown():
    page = f"<html><body><article><p>{BODY}</p></article></body></html>"
    site = Site({"https://www.plain.org/x": html(page)})
    out = extract_url("https://www.plain.org/x", fetcher_for(site), TODAY)
    assert out.status == "ok" and out.publisher == "plain.org"
    assert out.published_at is None


def test_pdf_text_and_creation_date():
    pdf = make_pdf("Industrial switch market grows " * 4)
    site = Site({"https://org.com/r.pdf": httpx.Response(200, content=pdf,
                                                         headers={"content-type": "application/pdf"})})
    out = extract_url("https://org.com/r.pdf", fetcher_for(site), TODAY)
    assert out.status == "ok" and out.content_type == "pdf"
    assert "Industrial switch market grows" in out.text
    assert out.published_at == date(2026, 1, 15)
    assert out.title == "Market Study"


def test_pdf_detected_without_content_type():
    pdf = make_pdf("Industrial switch market grows " * 4, creation=None)
    site = Site({"https://org.com/r": httpx.Response(200, content=pdf)})
    out = extract_url("https://org.com/r", fetcher_for(site), TODAY)
    assert out.status == "ok" and out.published_at is None


def test_restricted_domain_is_never_contacted():
    site = Site({})
    out = extract_url("https://cn.gii.tw/report/123", fetcher_for(site), TODAY)
    assert out.status == "restricted" and "gii.tw" in out.reason
    assert site.requests == []  # not even robots.txt


def test_redirect_to_restricted_domain_stops():
    site = Site({"https://short.ly/x": httpx.Response(302, headers={"location": "https://dataintelo.com/r"})})
    out = extract_url("https://short.ly/x", fetcher_for(site), TODAY)
    assert out.status == "restricted"
    assert all(r.url.host != "dataintelo.com" for r in site.requests)


def test_redirect_followed_and_final_url_kept():
    site = Site({"https://a.com/old": httpx.Response(301, headers={"location": "/new"}),
                 "https://a.com/new": html()})
    out = extract_url("https://a.com/old", fetcher_for(site), TODAY)
    assert out.status == "ok" and out.final_url == "https://a.com/new"


@pytest.mark.parametrize("code, status", [(401, "restricted"), (402, "restricted"),
                                          (403, "blocked"), (404, "failed"), (500, "failed")])
def test_http_errors(code, status):
    site = Site({"https://a.com/x": httpx.Response(code)})
    out = extract_url("https://a.com/x", fetcher_for(site), TODAY)
    assert out.status == status and str(code) in out.reason


def test_robots_disallow_is_blocked_and_page_not_requested():
    site = Site({"https://a.com/private/r": html()},
                robots={"a.com": "User-agent: *\nDisallow: /private/\n"})
    out = extract_url("https://a.com/private/r", fetcher_for(site), TODAY)
    assert out.status == "blocked" and "robots.txt" in out.reason
    assert [str(r.url) for r in site.requests] == ["https://a.com/robots.txt"]


def test_robots_rule_for_our_agent_only():
    site = Site({"https://a.com/r": html()},
                robots={"a.com": "User-agent: MIR-Digest\nDisallow: /\n\nUser-agent: *\nAllow: /\n"})
    assert extract_url("https://a.com/r", fetcher_for(site), TODAY).status == "blocked"


def test_robots_5xx_means_disallow_all():
    site = Site({"https://a.com/r": html()}, robots={"a.com": httpx.Response(503)})
    out = extract_url("https://a.com/r", fetcher_for(site), TODAY)
    assert out.status == "blocked" and "503" in out.reason


def test_robots_fetched_once_per_site():
    site = Site({"https://a.com/1": html(), "https://a.com/2": html()})
    f = fetcher_for(site)
    extract_url("https://a.com/1", f, TODAY)
    extract_url("https://a.com/2", f, TODAY)
    assert [str(r.url) for r in site.requests].count("https://a.com/robots.txt") == 1


def test_user_agent_sent_on_every_request():
    site = Site({"https://a.com/1": html()})
    extract_url("https://a.com/1", fetcher_for(site), TODAY)
    assert site.requests and all(r.headers["user-agent"] == UA for r in site.requests)


def test_at_least_one_second_between_requests_to_same_site():
    site = Site({"https://a.com/1": html(), "https://a.com/2": html(), "https://b.com/1": html()})
    clock = FakeClock()
    f = fetcher_for(site, clock)
    for url in ("https://a.com/1", "https://a.com/2", "https://b.com/1"):
        extract_url(url, f, TODAY)
    # a.com: robots, /1, /2 -> two waits; b.com: robots then /1 -> one wait
    assert clock.slept == [1.0, 1.0, 1.0]


def test_too_large_file_is_refused():
    big = httpx.Response(200, content=b"x" * (2 * 1024 * 1024), headers={"content-type": "text/html"})
    site = Site({"https://a.com/big": big})
    out = extract_url("https://a.com/big", fetcher_for(site), TODAY)
    assert out.status == "failed" and "MB" in out.reason


def test_too_little_text_is_failed():
    site = Site({"https://a.com/js": html("<html><body><div id='app'></div></body></html>")})
    out = extract_url("https://a.com/js", fetcher_for(site), TODAY)
    assert out.status == "failed" and "characters" in out.reason


def test_timeout_is_failed_with_reason():
    site = Site({"https://a.com/slow": httpx.ReadTimeout("slow")})
    out = extract_url("https://a.com/slow", fetcher_for(site), TODAY)
    assert out.status == "failed" and "timeout" in out.reason


def test_unsupported_type_is_failed():
    site = Site({"https://a.com/f.zip": httpx.Response(200, content=b"PK..",
                                                        headers={"content-type": "application/zip"})})
    out = extract_url("https://a.com/f.zip", fetcher_for(site), TODAY)
    assert out.status == "failed" and "application/zip" in out.reason


def pdf_with_flate_stream(raw_content: bytes) -> bytes:
    """One-page PDF whose content stream is zlib-compressed (FlateDecode)."""
    import zlib
    data = zlib.compress(raw_content, 9)
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R >>",
        b"<< /Length " + str(len(data)).encode() + b" /Filter /FlateDecode >>\nstream\n" + data + b"\nendstream",
    ]
    out, offsets = bytearray(b"%PDF-1.4\n"), []
    for i, obj in enumerate(objects, start=1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n".encode() + obj + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
    out += b"".join(f"{o:010d} 00000 n \n".encode() for o in offsets)
    out += f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF".encode()
    return bytes(out)


def blank_pdf(pages: int) -> bytes:
    import io
    from pypdf import PdfWriter
    writer = PdfWriter()
    for _ in range(pages):
        writer.add_blank_page(width=612, height=792)
    buf = io.BytesIO()
    writer.write(buf)
    return buf.getvalue()


def test_pdf_over_page_limit_is_failed():
    settings = ExtractSettings(**{**SETTINGS.__dict__, "max_pdf_pages": 2})
    out = extract.parse_pdf_isolated(blank_pdf(3), "https://a.com/r.pdf", settings)
    assert out.status == "failed" and "3 pages (limit 2)" in out.reason


def test_pdf_decompression_bomb_is_failed():
    # 5 MB of spaces compresses to a few KB; the limit is 1 MB per stream
    bomb = pdf_with_flate_stream(b"BT ET" + b" " * (5 * 1024 * 1024))
    assert len(bomb) < 50_000
    settings = ExtractSettings(**{**SETTINGS.__dict__, "pdf_max_decompressed_mb": 1})
    out = extract.parse_pdf_isolated(bomb, "https://a.com/bomb.pdf", settings)
    assert out.status == "failed" and out.reason.startswith("PDF:")


def test_pdf_total_decoded_size_is_limited():
    # three pages, each 0.6 MB decoded (under the 1 MB per-stream limit, 1.8 MB in total)
    import io
    from pypdf import PdfReader, PdfWriter
    page_pdf = pdf_with_flate_stream(b"BT ET" + b" " * (600 * 1024))
    writer = PdfWriter()
    for _ in range(3):
        writer.add_page(PdfReader(io.BytesIO(page_pdf)).pages[0])
    buf = io.BytesIO()
    writer.write(buf)
    settings = ExtractSettings(**{**SETTINGS.__dict__, "pdf_max_decompressed_mb": 1})
    out = extract.parse_pdf_isolated(buf.getvalue(), "https://a.com/many.pdf", settings)
    assert out.status == "failed" and "in total" in out.reason


def test_same_pdf_parses_with_default_limit():
    out = extract.parse_pdf_isolated(pdf_with_flate_stream(b"BT /F1 12 Tf 20 700 Td (Hello) Tj ET" + b" " * 1000),
                                     "https://a.com/ok.pdf", SETTINGS)
    assert out.status == "ok"


def test_pdf_parse_timeout_is_failed():
    settings = ExtractSettings(**{**SETTINGS.__dict__, "pdf_parse_timeout_seconds": 0.001})
    out = extract.parse_pdf_isolated(make_pdf("Industrial switch " * 4), "https://a.com/r.pdf", settings)
    assert out.status == "failed" and "took longer than 0.001s" in out.reason


def test_pdf_within_limits_is_parsed_in_child_process():
    out = extract.parse_pdf_isolated(make_pdf("Industrial switch market grows " * 4),
                                     "https://a.com/r.pdf", SETTINGS)
    assert out.status == "ok" and "Industrial switch" in out.text


def test_broken_pdf_is_failed_not_raised():
    site = Site({"https://a.com/b.pdf": httpx.Response(200, content=b"%PDF-1.4 garbage",
                                                        headers={"content-type": "application/pdf"})})
    assert extract_url("https://a.com/b.pdf", fetcher_for(site), TODAY).status == "failed"


# ---------- SSRF guard ----------

@pytest.mark.parametrize("url", [
    "http://localhost/admin",
    "http://metadata.internal/latest/meta-data/",
    "http://intranet.corp/report",
    "http://v6local.test/x",
    "http://127.0.0.1:8000/",
    "http://169.254.169.254/latest/meta-data/",
])
def test_internal_address_is_blocked_without_request(url):
    site = Site({})
    out = extract_url(url, fetcher_for(site), TODAY)
    assert out.status == "blocked" and "internal address" in out.reason
    assert site.requests == []


def test_redirect_to_internal_address_is_blocked():
    site = Site({"https://evil.com/x": httpx.Response(302, headers={
        "location": "http://169.254.169.254/latest/meta-data/"})})
    out = extract_url("https://evil.com/x", fetcher_for(site), TODAY)
    assert out.status == "blocked" and "169.254.169.254" in out.reason
    assert all(r.url.host != "169.254.169.254" for r in site.requests)


def test_non_http_scheme_is_blocked():
    site = Site({"https://a.com/x": httpx.Response(302, headers={"location": "file:///etc/passwd"})})
    out = extract_url("https://a.com/x", fetcher_for(site), TODAY)
    assert out.status == "blocked" and "scheme" in out.reason


def test_dns_failure_is_failed_not_blocked():
    import socket

    def no_dns(host, port, **_):
        raise socket.gaierror(11001, "getaddrinfo failed")

    client = httpx.Client(transport=httpx.MockTransport(Site({}).handler))
    f = PoliteFetcher(SETTINGS, client, resolver=no_dns)
    out = extract_url("https://gone.example/x", f, TODAY)
    assert out.status == "failed" and "DNS lookup failed" in out.reason


# ---------- run_extract ----------

@pytest.fixture
def engine(tmp_path):
    return db.init_db(db.get_engine(f"sqlite:///{(tmp_path / 'e.db').as_posix()}"))


def add(engine, url, **kw):
    with Session(engine) as session, session.begin():
        r = db.Report(url=url, source_domain=extract._host(url), keyword_id="TE-01",
                      snippet="search snippet", **kw)
        session.add(r)
        session.flush()
        return r.id


def get(engine, report_id):
    with Session(engine) as session:
        return session.get(db.Report, report_id)


def test_run_stores_results_and_logs_every_report(engine):
    ok_id = add(engine, "https://news.com/a")
    paid_id = add(engine, "https://cn.gii.tw/r")
    bad_id = add(engine, "https://news.com/missing")
    skipped = add(engine, "https://facebook.com/p", status="excluded")
    site = Site({"https://news.com/a": html()})

    s = run_extract(engine=engine, fetcher=fetcher_for(site), today=TODAY, run_id="run1")
    assert dict(s.counts) == {"ok": 1, "restricted": 1, "failed": 1}
    assert skipped not in s.report_ids

    ok = get(engine, ok_id)
    assert ok.extract_status == "ok" and "Industrial Ethernet" in ok.extracted_text
    assert ok.publisher == "Automation Weekly" and ok.published_at == date(2026, 3, 4)
    assert ok.extracted_at is not None and ok.final_url == "https://news.com/a"
    assert ok.status == "new"  # extract does not decide relevance or the date window

    paid = get(engine, paid_id)
    assert paid.extract_status == "restricted" and paid.extracted_text is None
    assert paid.snippet == "search snippet" and paid.url == "https://cn.gii.tw/r"  # link + snippet kept

    bad = get(engine, bad_id)
    assert bad.extract_status == "failed" and "404" in bad.extract_error

    log = db.recent_activity(run_id="run1", engine=engine)
    assert [r.step for r in reversed(log)] == ["extract", "extract", "extract", "extract_run"]
    errors = [r for r in log if r.step == "extract" and r.status == "error"]
    assert len(errors) == 1 and "404" in errors[0].error
    assert log[0].status == "error" and "1 reports failed" in log[0].error
    assert "restricted=1" in log[0].reason


def test_run_skips_already_extracted_unless_retry(engine):
    rid = add(engine, "https://news.com/a", extract_status="failed", extract_error="timeout after 20s")
    site = Site({"https://news.com/a": html()})
    assert run_extract(engine=engine, fetcher=fetcher_for(site), today=TODAY).total == 0
    s = run_extract(engine=engine, fetcher=fetcher_for(site), today=TODAY, retry_failed=True)
    assert s.counts["ok"] == 1 and get(engine, rid).extract_error is None


def test_retry_failed_skips_failures_that_would_fail_again(engine):
    add(engine, "https://news.com/a", extract_status="failed", extract_error="HTTP 404")
    site = Site({"https://news.com/a": html()})
    s = run_extract(engine=engine, fetcher=fetcher_for(site), today=TODAY, retry_failed=True)
    assert s.total == 0 and site.requests == []


def test_run_keeps_search_date_when_page_has_none(engine):
    rid = add(engine, "https://plain.org/x", published_at=date(2026, 5, 1))
    page = f"<html><body><article><p>{BODY}</p></article></body></html>"
    run_extract(engine=engine, fetcher=fetcher_for(Site({"https://plain.org/x": html(page)})), today=TODAY)
    assert get(engine, rid).published_at == date(2026, 5, 1)
