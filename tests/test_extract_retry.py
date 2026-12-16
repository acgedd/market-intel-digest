"""s23 R1: retry rules, pinned DNS (anti DNS rebinding), PDF memory limit. No internet."""

import socket
import sys
import threading
from datetime import date
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace

import httpcore
import httpx
import pytest
from sqlalchemy.orm import Session

from mir import db, extract
from mir.extract import PoliteFetcher, extract_url, is_retryable, run_extract
from mir.settings import ExtractSettings
from tests.test_extract import ARTICLE, SETTINGS, TODAY, Site, fetcher_for, html, make_pdf

PUBLIC_IP = "93.184.216.34"


# ---------- is_retryable ----------

@pytest.mark.parametrize("reason", [
    "timeout after 20s",
    "network error: ConnectError: x",
    "network error: ConnectError: DNS lookup failed for a.example: boom",
    "HTTP 500",
    "HTTP 503",
])
def test_retryable_reasons(reason):
    assert is_retryable(reason)


@pytest.mark.parametrize("reason", [
    "HTTP 404", "HTTP 403 (site refused access)", "HTTP 429", "robots.txt disallows /",
    "unsupported content type: x", "PDF: bad", "PDF 超過記憶體上限", "only 10 characters extracted from html",
    "more than 5 redirects", "", None,
])
def test_not_retryable_reasons(reason):
    assert not is_retryable(reason)


# ---------- selection and bookkeeping ----------

@pytest.fixture
def engine(tmp_path):
    return db.init_db(db.get_engine(f"sqlite:///{(tmp_path / 'r.db').as_posix()}"))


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


def failed(engine, url, error, retries=None, gave_up=None):
    return add(engine, url, extract_status="failed", extract_error=error,
               extract_retries=retries, extract_gave_up=gave_up)


def test_retry_selects_only_retryable_under_limit(engine):
    first = failed(engine, "https://a.com/1", "timeout after 20s", retries=0)
    failed(engine, "https://a.com/2", "timeout after 20s", retries=3)
    failed(engine, "https://a.com/3", "HTTP 404")
    failed(engine, "https://a.com/4", "HTTP 503", retries=1, gave_up=True)
    fifth = failed(engine, "https://a.com/5", "network error: ConnectError: x", retries=2)
    fresh = add(engine, "https://a.com/6")
    with Session(engine) as session:
        picked = [r.id for r in extract.select_reports(session, retry_failed=True)]
        plain = [r.id for r in extract.select_reports(session)]
    assert picked == [first, fifth, fresh]
    assert plain == [fresh]


def test_retry_limit_is_a_parameter(engine):
    rid = failed(engine, "https://a.com/1", "timeout after 20s", retries=1)
    with Session(engine) as session:
        assert extract.select_reports(session, retry_failed=True, max_retries=1) == []
        assert [r.id for r in extract.select_reports(session, retry_failed=True, max_retries=2)] == [rid]


def test_select_limit_counts_only_selected_reports(engine):
    failed(engine, "https://a.com/1", "HTTP 404")
    wanted = failed(engine, "https://a.com/2", "timeout after 20s")
    with Session(engine) as session:
        assert [r.id for r in extract.select_reports(session, retry_failed=True, limit=1)] == [wanted]


def test_third_retry_failure_marks_gave_up(engine):
    rid = failed(engine, "https://a.com/1", "timeout after 20s", retries=2)
    site = Site({"https://a.com/1": httpx.ReadTimeout("slow")})
    s = run_extract(engine=engine, fetcher=fetcher_for(site), today=TODAY, retry_failed=True,
                    run_id="r1")
    assert s.counts["failed"] == 1
    r = get(engine, rid)
    assert r.extract_retries == 3 and r.extract_gave_up is True
    assert r.extract_status == "failed" and "timeout after" in r.extract_error
    assert "永久失敗" in r.extract_error and "3" in r.extract_error
    row = [a for a in db.recent_activity(run_id="r1", engine=engine) if a.step == "extract"][0]
    assert row.status == "error" and "永久失敗" in row.error
    # selected no more afterwards
    with Session(engine) as session:
        assert extract.select_reports(session, retry_failed=True) == []


def test_failed_retry_below_limit_counts_but_does_not_give_up(engine):
    rid = failed(engine, "https://a.com/1", "HTTP 502", retries=None)
    site = Site({"https://a.com/1": httpx.Response(502)})
    run_extract(engine=engine, fetcher=fetcher_for(site), today=TODAY, retry_failed=True)
    r = get(engine, rid)
    assert r.extract_retries == 1 and not r.extract_gave_up
    assert r.extract_error == "HTTP 502"


def test_retry_success_clears_error(engine):
    rid = failed(engine, "https://a.com/1", "timeout after 20s", retries=1)
    site = Site({"https://a.com/1": html()})
    s = run_extract(engine=engine, fetcher=fetcher_for(site), today=TODAY, retry_failed=True)
    assert s.counts["ok"] == 1
    r = get(engine, rid)
    assert r.extract_status == "ok" and r.extract_error is None
    assert "Industrial Ethernet" in r.extracted_text and not r.extract_gave_up


def test_first_attempt_failure_is_not_a_retry(engine):
    rid = add(engine, "https://a.com/1")
    site = Site({"https://a.com/1": httpx.ReadTimeout("slow")})
    run_extract(engine=engine, fetcher=fetcher_for(site), today=TODAY, retry_failed=True)
    r = get(engine, rid)
    assert r.extract_status == "failed" and not r.extract_retries and not r.extract_gave_up


def test_max_retries_argument_sets_give_up_point(engine):
    rid = failed(engine, "https://a.com/1", "timeout after 20s", retries=0)
    site = Site({"https://a.com/1": httpx.ReadTimeout("slow")})
    run_extract(engine=engine, fetcher=fetcher_for(site), today=TODAY, retry_failed=True, max_retries=1)
    r = get(engine, rid)
    assert r.extract_retries == 1 and r.extract_gave_up is True


def test_cli_explains_every_requested_id_that_was_not_selected(engine, monkeypatch, capsys):
    gave_up = failed(engine, "https://a.com/1", "timeout after 20s", retries=3, gave_up=True)
    cannot = failed(engine, "https://a.com/2", "HTTP 404")
    done = add(engine, "https://a.com/3", extract_status="ok")
    later = failed(engine, "https://a.com/4", "timeout after 20s")
    ids = [gave_up, cannot, done, later, 9999]
    lines = extract.explain_unselected(engine, ids, [later], retry_failed=True)
    text = "\n".join(lines)
    assert len(lines) == 4
    assert f"#{gave_up} gave up after 3 retries" in text
    assert f"#{cannot} failure not retryable: HTTP 404" in text
    assert f"#{done} already extracted" in text
    assert "#9999 report not found" in text
    assert f"#{later}" not in text
    # without --retry-failed a failed report says how to retry
    assert "--retry-failed" in extract.explain_unselected(engine, [later], [], retry_failed=False)[0]

    # end to end through main(): the line is printed
    monkeypatch.setattr(extract, "get_engine", lambda *a, **k: engine)
    monkeypatch.setattr(extract, "init_db", lambda e=None: engine)
    assert extract.main(["--ids", str(gave_up), "--retry-failed"]) == 0
    out = capsys.readouterr().out
    assert f"#{gave_up} gave up after 3 retries" in out and "處理 0 篇" in out


# ---------- pinned DNS ----------

class LocalServer:
    """Real HTTP server on 127.0.0.1 (random port) that records every request."""

    def __init__(self, body: str):
        outer = self
        self.requests: list[tuple[str, str]] = []

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):  # noqa: N802
                outer.requests.append((self.path, self.headers.get("Host", "")))
                if self.path == "/robots.txt":
                    self.send_response(404)
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                if self.path == "/redir":
                    self.send_response(302)
                    self.send_header("Location", f"http://second.example:{outer.port}/y")
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                data = body.encode()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *_):
                pass

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *exc):
        self.httpd.shutdown()
        self.httpd.server_close()


def test_rebinding_never_connects_to_internal_ip():
    """DNS answers public once (the check), then 127.0.0.1 (the connection)."""
    with LocalServer(ARTICLE) as server:
        calls = []

        def rebinding_resolver(host, port, **_):
            calls.append(host)
            ip = PUBLIC_IP if len(calls) == 1 else "127.0.0.1"
            return [(None, None, None, "", (ip, port))]

        fetcher = PoliteFetcher(SETTINGS, resolver=rebinding_resolver)
        try:
            out = extract_url(f"http://rebind.example:{server.port}/x", fetcher, TODAY)
        finally:
            fetcher.close()
    assert len(calls) >= 2, "the transport must resolve again itself"
    assert out.status == "blocked" and "internal address" in out.reason
    assert server.requests == []


def test_redirect_hop_is_pinned_too():
    """First site is fine; the redirect target answers public once, then internal."""
    with LocalServer(ARTICLE) as server:
        seen = {}

        def resolver(host, port, **_):
            seen[host] = seen.get(host, 0) + 1
            internal = host == "second.example" and seen[host] > 1
            return [(None, None, None, "", ("127.0.0.1" if internal else PUBLIC_IP, port))]

        backend = RecordingBackend(server.port)
        fetcher = PoliteFetcher(SETTINGS, extract.make_pinned_client(5, resolver, backend=backend),
                                resolver=resolver)
        try:
            out = extract_url("http://first.example/redir", fetcher, TODAY)
        finally:
            fetcher.close()
    assert out.status == "blocked" and "second.example" in out.reason and "127.0.0.1" not in out.reason
    assert PUBLIC_IP in backend.hosts and "127.0.0.1" not in backend.hosts
    assert [p for p, _ in server.requests if p != "/robots.txt"] == ["/redir"]


class RecordingBackend(httpcore.SyncBackend):
    """Records the host it is asked to connect to, then connects to the local test server."""

    def __init__(self, port):
        self.port, self.hosts = port, []

    def connect_tcp(self, host, port, timeout=None, local_address=None, socket_options=None):
        self.hosts.append(host)
        return super().connect_tcp("127.0.0.1", self.port, timeout, local_address, socket_options)


def test_pinned_connection_keeps_host_header():
    with LocalServer(ARTICLE) as server:
        backend = RecordingBackend(server.port)

        def resolver(host, port, **_):
            return [(None, None, None, "", (PUBLIC_IP, port))]

        client = extract.make_pinned_client(5, resolver, backend=backend)
        fetcher = PoliteFetcher(SETTINGS, client, resolver=resolver)
        try:
            out = extract_url("http://example.test/page", fetcher, TODAY)
        finally:
            fetcher.close()
    assert out.status == "ok" and "Industrial Ethernet" in out.text
    assert backend.hosts and set(backend.hosts) == {PUBLIC_IP}  # connected to the vetted IP, not the name
    assert server.requests and all(host == "example.test" for _, host in server.requests)
    assert {path for path, _ in server.requests} == {"/robots.txt", "/page"}


def test_backend_tries_next_vetted_address_when_one_fails():
    calls = []

    class Flaky(httpcore.SyncBackend):
        def connect_tcp(self, host, port, timeout=None, local_address=None, socket_options=None):
            calls.append(host)
            if host == "93.184.216.34":
                raise httpcore.ConnectError("refused")
            return "stream"

    def resolver(host, port, **_):
        return [(None, None, None, "", ("93.184.216.34", port)), (None, None, None, "", ("1.1.1.1", port))]

    backend = extract.PinnedBackend(resolver, Flaky())
    assert backend.connect_tcp("x.example", 80) == "stream"
    assert calls == ["93.184.216.34", "1.1.1.1"]


def test_backend_refuses_when_any_address_is_internal():
    def resolver(host, port, **_):
        return [(None, None, None, "", (PUBLIC_IP, port)), (None, None, None, "", ("10.0.0.5", port))]

    with pytest.raises(extract.UnsafeAddress):
        extract.PinnedBackend(resolver, httpcore.SyncBackend()).connect_tcp("x.example", 80)


def test_backend_dns_failure_is_a_connect_error():
    def resolver(host, port, **_):
        raise socket.gaierror(11001, "getaddrinfo failed")

    with pytest.raises(httpcore.ConnectError):
        extract.PinnedBackend(resolver, httpcore.SyncBackend()).connect_tcp("gone.example", 80)


def test_default_fetcher_client_uses_pinned_backend():
    fetcher = PoliteFetcher(SETTINGS, resolver=lambda *a, **k: [])
    try:
        pool = fetcher.client._transport._pool
        assert isinstance(pool._network_backend, extract.PinnedBackend)
    finally:
        fetcher.close()


# ---------- PDF memory limit ----------

class FakeConn:
    def __init__(self):
        self.sent = []

    def send(self, item):
        self.sent.append(item)

    def close(self):
        pass


def fake_resource(hard=-1, fail=None):
    calls = []

    def setrlimit(which, limits):
        if fail:
            raise fail
        calls.append((which, limits))

    return SimpleNamespace(RLIMIT_AS=9, RLIM_INFINITY=-1, setrlimit=setrlimit,
                           getrlimit=lambda which: (hard, hard)), calls


def test_pdf_memory_limit_set_on_posix(monkeypatch):
    res, calls = fake_resource()
    monkeypatch.setitem(sys.modules, "resource", res)
    monkeypatch.setattr(extract, "os", SimpleNamespace(name="posix"))
    conn = FakeConn()
    extract._pdf_worker(conn, make_pdf("Industrial switch market grows " * 4), "https://a.com/r.pdf",
                        300, 50 * 1024 * 1024, 1024 * 1024 * 1024)
    assert calls == [(9, (1024 * 1024 * 1024, 1024 * 1024 * 1024))]
    assert conn.sent[0][0] == "ok"


def test_pdf_memory_limit_never_above_current_hard_limit(monkeypatch):
    res, calls = fake_resource(hard=512 * 1024 * 1024)
    monkeypatch.setitem(sys.modules, "resource", res)
    monkeypatch.setattr(extract, "os", SimpleNamespace(name="posix"))
    extract._apply_memory_limit(1024 * 1024 * 1024)
    assert calls == [(9, (512 * 1024 * 1024, 512 * 1024 * 1024))]


def test_pdf_still_parsed_when_memory_limit_cannot_be_set(monkeypatch):
    res, calls = fake_resource(fail=ValueError("current limit exceeds maximum limit"))
    monkeypatch.setitem(sys.modules, "resource", res)
    monkeypatch.setattr(extract, "os", SimpleNamespace(name="posix"))
    conn = FakeConn()
    extract._pdf_worker(conn, make_pdf("Industrial switch market grows " * 4), "https://a.com/r.pdf",
                        300, 50 * 1024 * 1024, 1024 * 1024 * 1024)
    assert calls == [] and conn.sent[0][0] == "ok"


def test_pdf_memory_limit_not_set_on_windows(monkeypatch):
    res, calls = fake_resource()
    monkeypatch.setitem(sys.modules, "resource", res)
    monkeypatch.setattr(extract, "os", SimpleNamespace(name="nt"))
    conn = FakeConn()
    extract._pdf_worker(conn, make_pdf("Industrial switch market grows " * 4), "https://a.com/r.pdf",
                        300, 50 * 1024 * 1024, 1024 * 1024 * 1024)
    assert calls == [] and conn.sent[0][0] == "ok"


def test_pdf_memory_error_becomes_clear_failure(monkeypatch):
    def boom(*_a, **_k):
        raise MemoryError

    monkeypatch.setattr(extract, "parse_pdf", boom)
    conn = FakeConn()
    extract._pdf_worker(conn, b"x", "https://a.com/r.pdf", 300, 1, 0)
    assert conn.sent == [("memory", "")]


def test_pdf_memory_failure_reason_in_parent(monkeypatch):
    class FakeProc:
        exitcode = 0

        def __init__(self, *a, **k):
            pass

        def start(self):
            pass

        def is_alive(self):
            return False

        def join(self, *_):
            pass

    class FakeReceiver:
        def poll(self, _t):
            return True

        def recv(self):
            return ("memory", "")

        def close(self):
            pass

    class FakeCtx:
        def Pipe(self, duplex=False):  # noqa: N802
            return FakeReceiver(), SimpleNamespace(close=lambda: None)

        Process = FakeProc

    monkeypatch.setattr(extract.multiprocessing, "get_context", lambda _m: FakeCtx())
    out = extract.parse_pdf_isolated(b"x", "https://a.com/r.pdf", SETTINGS)
    assert out.status == "failed" and "記憶體上限" in out.reason
    assert not is_retryable(out.reason)


def test_pdf_memory_setting_default_and_project_config():
    from mir.settings import EXTRACT_SETTINGS_PATH, load_extract_settings
    assert ExtractSettings(**SETTINGS.__dict__).pdf_max_memory_mb == 1024
    assert load_extract_settings(EXTRACT_SETTINGS_PATH).pdf_max_memory_mb == 1024
