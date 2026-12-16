"""Hardening of everything that reads somebody else's answer: servers, addresses, pages and texts made to hurt.

No internet: a fake transport, or a server on 127.0.0.1 that the pinned backend is pointed at. Work that could run for
minutes when a limit is missing runs in a child process that is stopped (takes_at_most), so a regression is a failed
test and not a hanging one.

1. one layer of gzip, decoded under the size limit             5. pages with absurd tags, pages that take too long
2. one deadline for a whole fetch, held at the socket          6. addresses: passwords, malformed, signed, internal
3. the restricted list and the host that is really contacted   7. the text of a PDF before it is stored
4. text functions take linear time and match what they matched before
"""

from __future__ import annotations

import dataclasses
import gzip
import json
import multiprocessing
import random
import re
import socket
import threading
import time
import tracemalloc
import zlib

import httpcore
import httpx
import pytest

from mir import db, extract, fullreport, newsletter, prompts, review, summarize
from mir.settings import load_fullreport_settings
from tests import test_extract as te
from tests.full_report_b_support import (PAGE, PDF_URL, Web, add_report, article, fetcher, frs, get,  # noqa: F401
                                         link, make_engine, page, pdf, pdf_bytes, pdf_dir, redirect, rows, run,
                                         stored_files)

SITE = "https://vendor.example"


@pytest.fixture
def engine(tmp_path):
    return make_engine(tmp_path)


# ---------- helpers ----------

def _child(conn, name: str, args: tuple) -> None:
    started = time.perf_counter()
    value = globals()[name](*args)
    conn.send((time.perf_counter() - started, value))
    conn.close()


def takes_at_most(seconds: float, name: str, *args):
    """Run the function `name` of this module in a child process; its result, or a failed test after the limit."""
    ctx = multiprocessing.get_context("spawn")
    receiver, sender = ctx.Pipe(duplex=False)
    proc = ctx.Process(target=_child, args=(sender, name, args), daemon=True)
    proc.start()
    sender.close()
    try:
        assert receiver.poll(seconds + 10), f"{name}{args[:2]} did not end within {seconds:g} s"
        took, value = receiver.recv()
    finally:
        if proc.is_alive():
            proc.kill()
        proc.join(5)
    assert took < seconds, f"{name}{args[:2]} took {took:.1f} s"
    return value


def answer(content: bytes, *encodings: str, content_type: str = "text/html; charset=utf-8", code: int = 200):
    """An answer whose bytes go over the wire exactly as given (httpx.Response(content=...) would decode them)."""
    headers = [("content-type", content_type)] + [("content-encoding", e) for e in encodings]
    return lambda: httpx.Response(code, headers=headers, stream=Wire([content]))


class Wire(httpx.SyncByteStream):
    def __init__(self, pieces):
        self.pieces = pieces

    def __iter__(self):
        yield from self.pieces


def extracted(web: Web, url: str = PAGE, **changes) -> extract.Outcome:
    return extract.extract_url(url, fetcher(web, **changes), te.TODAY)


# ======================================================================
# 1. one layer of gzip, decoded under the size limit
# ======================================================================

HTML = article().encode()


def test_only_gzip_is_asked_for():
    web = Web({PAGE: page(article())}, robots={"vendor.example": "User-agent: *\nAllow: /\n"})
    assert extracted(web).status == "ok"
    assert [r.headers["accept-encoding"] for r in web.requests] == ["gzip", "gzip"]      # robots.txt and the page


@pytest.mark.parametrize("encodings", [(), ("gzip",), ("GZIP",), ("x-gzip",), ("identity",), ("gzip, identity",),
                                       ("",), ("none",), ("UTF-8",)])
def test_a_plain_and_a_gzip_answer_are_read(encodings):
    body = gzip.compress(HTML) if "gzip" in "".join(encodings).lower() else HTML
    _, got, _, _ = fetcher(Web({PAGE: answer(body, *encodings)})).fetch(PAGE)
    assert got == HTML


@pytest.mark.parametrize("pieces", [1, 7, 100_000])
def test_a_gzip_answer_of_several_members_is_read_whole(pieces):
    parts = [HTML, b"", b"second " * 300, "第三段".encode()]
    wire = b"".join(gzip.compress(p) for p in parts) + b"\0" * 50              # tar and tape tools pad with zeros
    cut = [wire[i:i + pieces] for i in range(0, len(wire), pieces)]
    web = Web({PAGE: lambda: httpx.Response(200, headers={"content-encoding": "gzip"}, stream=Wire(cut))})
    assert fetcher(web).fetch(PAGE)[1] == b"".join(parts)


@pytest.mark.parametrize("after", [b"\r\n", b"garbage", b"\x1f", b"\x1f\x8bnot a member"])
def test_bytes_after_the_gzip_data_are_ignored(after):
    assert fetcher(Web({PAGE: answer(gzip.compress(HTML) + after, "gzip")})).fetch(PAGE)[1] == HTML


def test_an_empty_gzip_answer_is_an_empty_page():
    assert fetcher(Web({PAGE: answer(b"", "gzip")})).fetch(PAGE)[1] == b""


@pytest.mark.parametrize("wire", [gzip.compress(HTML)[:-9], gzip.compress(HTML)[:-4], gzip.compress(HTML)[:5],
                                  gzip.compress(HTML) + gzip.compress(HTML)[:-9],
                                  HTML, gzip.compress(HTML)[:20] + b"\xff" * 200])
def test_a_cut_or_broken_gzip_answer_is_a_failure_worth_a_retry_not_half_a_page(wire):
    """The transfer went wrong: the same class of failure as a connection that ends early."""
    out = extracted(Web({PAGE: answer(wire, "gzip")}))
    assert out.status == "failed" and out.reason.startswith("network error: ") and extract.is_retryable(out.reason)
    assert out.text is None


REFUSED = [("gzip, gzip",), ("gzip", "gzip"), ("gzip", "br"), ("br",), ("deflate",), ("zstd",), ("compress",),
           ("gzip, identity, gzip",)]


@pytest.mark.parametrize("encodings", REFUSED)
def test_nested_and_unknown_compression_is_refused_with_the_reason(encodings):
    out = extracted(Web({PAGE: answer(gzip.compress(gzip.compress(HTML)), *encodings)}))
    assert out.status == "failed" and "Content-Encoding" in out.reason and ", ".join(encodings) in out.reason
    assert not extract.is_retryable(out.reason)


def test_780_bytes_never_become_hundreds_of_megabytes():
    zeros = zlib.compressobj(9, zlib.DEFLATED, 31)
    inner = b"".join(zeros.compress(bytes(1 << 20)) for _ in range(400)) + zeros.flush()
    outer = gzip.compress(inner, 9)
    assert len(outer) < 5000
    bomb = gzip.compress(bytes(60 << 20), 9)                                    # one layer, 60 MB
    for wire, encodings in ((outer, ("gzip, gzip",)), (inner, ("gzip",)), (bomb, ("gzip",))):
        f = fetcher(Web({PDF_URL: answer(wire, *encodings, content_type="application/pdf")}))       # limit: 1 MB
        tracemalloc.start()
        try:
            with pytest.raises((extract.DownloadTooLarge, extract.UnsupportedEncoding)):
                f.fetch(PDF_URL)
            assert tracemalloc.get_traced_memory()[1] < 8 << 20
        finally:
            tracemalloc.stop()


def test_the_bytes_on_the_wire_count_too():
    """Compressed data that expands to nothing: thousands of empty members."""
    empty = gzip.compress(b"")
    with pytest.raises((extract.DownloadTooLarge, extract.UnsupportedEncoding)):
        fetcher(Web({PAGE: answer(empty * 60_000, "gzip")})).fetch(PAGE)
    header_only = b"\x1f\x8b\x08\x08" + b"\0" * 6 + b"a" * (2 << 20)            # a file name that never ends
    with pytest.raises(extract.DownloadTooLarge):
        fetcher(Web({PAGE: answer(header_only, "gzip")})).fetch(PAGE)


def test_robots_txt_goes_through_the_same_door():
    for wire, encodings in ((gzip.compress(gzip.compress(b"User-agent: *")), ("gzip, gzip",)),
                            (gzip.compress(bytes(20 << 20)), ("gzip",))):
        web = RobotsWeb({PAGE: page(article())}, answer(wire, *encodings))
        out = extracted(web)
        assert out.status == "failed" and web.fetched() == []
    allowed = RobotsWeb({PAGE: page(article())}, answer(gzip.compress(b"User-agent: *\nDisallow: /news/\n"), "gzip"))
    out = extracted(allowed)
    assert out.status == "blocked" and "robots.txt" in out.reason               # a compressed robots.txt is obeyed


class RobotsWeb(Web):
    """A web whose robots.txt of vendor.example is any answer (not only text)."""

    def __init__(self, routes, robots_answer):
        super().__init__(routes)
        self.robots_answer = robots_answer

    def handler(self, request):
        if request.url.path == "/robots.txt" and request.url.host == "vendor.example":
            self.requests.append(request)
            return self.robots_answer()
        return super().handler(request)


def test_the_full_report_step_says_which_compression_it_does_not_read(engine, frs, pdf_dir):
    good = f"{SITE}/files/ot-security.pdf"
    rid = add_report(engine, links=[link(), link(good)])
    run(engine, Web({PDF_URL: answer(b"\x8b\x00", "br"), good: pdf(pdf_bytes())}), frs)
    assert get(engine, rid).report_access == "free"                             # the next candidate was tried
    alone = add_report(engine, f"{SITE}/news/2", links=[link()])
    run(engine, Web({PDF_URL: answer(b"\x8b\x00", "br")}), frs)
    r = get(engine, alone)
    assert r.report_access == "failed" and r.report_error == f"不支援的壓縮格式（br）：{PDF_URL}"
    assert not fullreport.is_retryable(r.report_error)


# ======================================================================
# 2. one deadline for a whole fetch, held at the socket
# ======================================================================

class Loopback:
    """A server on 127.0.0.1 that hands every connection to a function, and a fetcher whose connections end there."""

    def __init__(self, talk):
        self.talk, self.stop = talk, threading.Event()
        self.listener = socket.socket()
        self.listener.bind(("127.0.0.1", 0))
        self.listener.listen(16)
        self.port = self.listener.getsockname()[1]
        threading.Thread(target=self._serve, daemon=True).start()

    def _serve(self):
        while True:
            try:
                conn, _ = self.listener.accept()
            except OSError:
                return
            threading.Thread(target=self._one, args=(conn,), daemon=True).start()

    def _one(self, conn):
        try:
            with conn:
                self.talk(self, conn)
        except OSError:
            pass

    def fetcher(self, **changes) -> extract.PoliteFetcher:
        port = self.port

        class ToLoopback(httpcore.SyncBackend):
            def connect_tcp(self, host, _port, **kw):
                return super().connect_tcp("127.0.0.1", port, **kw)
        settings = dataclasses.replace(te.SETTINGS, **{"timeout_seconds": 1, "max_download_seconds": 2, **changes})
        client = extract.make_pinned_client(settings.timeout_seconds, te.fake_resolver, backend=ToLoopback())
        return extract.PoliteFetcher(settings, client, resolver=te.fake_resolver)

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.stop.set()
        self.listener.close()


def stopped(server: Loopback, url: str, **changes) -> Exception:
    """The exception fetch() ends with; a failed test when it is still waiting after 8 seconds."""
    ended = []
    fetching = server.fetcher(**changes)

    def go():
        try:
            ended.append(fetching.fetch(url))
        except Exception as exc:  # noqa: BLE001 - handed to the test
            ended.append(exc)
    thread = threading.Thread(target=go, daemon=True)
    thread.start()
    thread.join(8)
    assert not thread.is_alive(), "the fetch is still waiting"
    assert isinstance(ended[0], Exception), ended[0]
    return ended[0]


NO_ROBOTS = b"HTTP/1.1 404 Not Found\r\nContent-Length: 0\r\nConnection: close\r\n\r\n"


def drip_header(server, conn):
    if conn.recv(65536).startswith(b"GET /robots.txt"):
        return conn.sendall(NO_ROBOTS)
    conn.sendall(b"HTTP/1.1 200 OK\r\nX-A: ")
    while not server.stop.is_set():
        conn.sendall(b"a")
        time.sleep(0.1)


def early_hints(server, conn):
    if conn.recv(65536).startswith(b"GET /robots.txt"):
        return conn.sendall(NO_ROBOTS)
    while not server.stop.is_set():
        conn.sendall(b"HTTP/1.1 103 Early Hints\r\n\r\n")
        time.sleep(0.02)


def drip_robots(server, conn):
    conn.recv(65536)
    conn.sendall(b"HTTP/1.1 200 OK\r\nContent-Type: text/plain\r\n\r\n")
    while not server.stop.is_set():
        conn.sendall(b"#")
        time.sleep(0.1)


def drip_handshake(server, conn):
    conn.recv(65536)
    conn.sendall(b"\x16\x03\x03\x40\x00")                   # a TLS record of 16 KB that comes one byte at a time
    while not server.stop.is_set():
        conn.sendall(b"\x02")
        time.sleep(0.1)


@pytest.mark.parametrize("talk, url", [(drip_header, "http://a.example/x.pdf"), (early_hints, "http://a.example/x.pdf"),
                                       (drip_robots, "http://a.example/x.pdf"),
                                       (drip_handshake, "https://a.example/x.pdf")])
def test_a_server_that_never_finishes_is_stopped(talk, url):
    with Loopback(talk) as server:
        exc = stopped(server, url, min_interval_seconds=0.01)
    assert isinstance(exc, httpx.TimeoutException)
    if talk is not drip_handshake:                          # (a handshake is also held by the limit of one wait)
        assert isinstance(exc, extract.DownloadTooSlow) and exc.seconds == 2


def test_silence_is_still_the_timeout_of_one_wait():
    with Loopback(lambda server, conn: server.stop.wait(10)) as server:
        exc = stopped(server, "http://a.example/x.pdf", max_download_seconds=30)
    assert isinstance(exc, httpx.ReadTimeout) and not isinstance(exc, extract.DownloadTooSlow)
    assert extract.timeout_seconds_of(exc, te.SETTINGS) == te.SETTINGS.timeout_seconds


def test_a_normal_answer_over_a_real_socket_is_complete():
    def talk(_server, conn):
        if conn.recv(65536).startswith(b"GET /robots.txt"):
            return conn.sendall(NO_ROBOTS)
        wire = gzip.compress(HTML)
        conn.sendall(b"HTTP/1.1 200 OK\r\nContent-Type: text/html\r\nContent-Encoding: gzip\r\nContent-Length: "
                     + str(len(wire)).encode() + b"\r\nConnection: close\r\n\r\n")
        for i in range(0, len(wire), 40):
            conn.sendall(wire[i:i + 40])
    with Loopback(talk) as server:
        early, body, final_url, kind = server.fetcher(min_interval_seconds=0.01).fetch("http://a.example/x")
    assert (early, body, final_url, kind) == (None, HTML, "http://a.example/x", "text/html")


class SlowWeb(Web):
    """Every request takes `seconds` on the fake clock."""

    def __init__(self, routes, clock, seconds, robots=None):
        super().__init__(routes, robots)
        self.clock, self.seconds = clock, seconds

    def handler(self, request):
        self.clock.now += self.seconds
        return super().handler(request)


def chain(hops: int) -> dict:
    routes = {f"{SITE}/{i}": redirect(f"{SITE}/{i + 1}") for i in range(hops)}
    return {**routes, f"{SITE}/{hops}": page(article())}


def test_redirects_and_robots_txt_share_one_deadline():
    clock = te.FakeClock()
    web = SlowWeb(chain(4), clock, 9)                       # robots.txt and 5 requests: 54 s in all
    settings = dataclasses.replace(te.SETTINGS, max_download_seconds=30)
    with pytest.raises(extract.DownloadTooSlow):
        te.fetcher_for(web, clock=clock, settings=settings).fetch(f"{SITE}/0")
    assert len(web.requests) == 4
    clock = te.FakeClock()
    web = SlowWeb(chain(4), clock, 4)                       # 24 s: inside the limit
    assert te.fetcher_for(web, clock=clock, settings=settings).fetch(f"{SITE}/0")[2] == f"{SITE}/4"


def test_our_own_pause_between_two_requests_is_not_the_servers_time():
    clock = te.FakeClock()
    settings = dataclasses.replace(te.SETTINGS, min_interval_seconds=20, max_download_seconds=30)
    f = te.fetcher_for(Web(chain(4)), clock=clock, settings=settings)
    assert f.fetch(f"{SITE}/0")[2] == f"{SITE}/4" and clock.slept == [20] * 5


def test_every_fetch_gets_its_own_deadline():
    clock = te.FakeClock()
    web = SlowWeb({f"{SITE}/{i}": page(article()) for i in range(6)}, clock, 9)
    f = te.fetcher_for(web, clock=clock, settings=dataclasses.replace(te.SETTINGS, max_download_seconds=20))
    for i in range(6):
        assert f.fetch(f"{SITE}/{i}")[0] is None


# ======================================================================
# 3. the restricted list, and the host that is really contacted
# ======================================================================

def test_a_robots_txt_that_redirects_to_a_restricted_site_does_not_contact_it(engine, frs, pdf_dir):
    web = RobotsWeb({PDF_URL: pdf(pdf_bytes()), PAGE: page(article())}, redirect("https://www.gii.tw/robots.txt"))
    out = extracted(web)
    assert out.status == "blocked" and "robots.txt" in out.reason and "gii.tw" in out.reason
    assert web.hosts() == {"vendor.example"} and web.fetched() == []
    rid = add_report(engine, links=[link()])
    run(engine, web, frs)
    assert web.hosts() == {"vendor.example"} and "robots.txt 不允許" in get(engine, rid).report_error


DOTS = ["gii\u3002tw", "gii\uff0etw", "gii\uff61tw", "www.gii\u3002tw", "cn\u3002gii\uff0etw", "gii.tw\u3002", "GII.tw.",
        "gii.tw.."]


@pytest.mark.parametrize("host", DOTS)
def test_another_way_to_write_a_dot_does_not_get_around_the_list(engine, frs, pdf_dir, host):
    to = lambda: httpx.Response(302, headers=[(b"location", f"https://{host}/r.pdf".encode())])     # noqa: E731
    web = Web({PAGE: to, f"{SITE}/hop": to})
    assert extracted(web, f"https://{host}/report").status == "restricted" and web.requests == []
    assert extracted(web).status == "restricted"
    own = add_report(engine, f"https://{host}/report", links=[link()])
    linked = add_report(engine, f"{SITE}/news/2", links=[link(f"https://{host}/r.pdf")])
    hop = add_report(engine, f"{SITE}/news/3", links=[link(f"{SITE}/hop")])
    run(engine, web, frs)
    assert web.hosts() == {"vendor.example"}
    assert [get(engine, i).report_access for i in (own, linked, hop)] == ["paid"] * 3


@pytest.mark.parametrize("host", ["gii%2etw", "vendor.example\\.gii.tw", "vendor.example\\", "ven dor.example",
                                  "\uff47ii.tw", "gi\u00adi.tw", "ven*dor.example", "xn--\u3002example"])
def test_a_host_the_two_url_readers_do_not_agree_on_is_refused(host):
    web = Web({})
    f = fetcher(web)
    with pytest.raises((extract.MalformedUrl, extract.UnsafeAddress)):
        f.fetch(f"https://{host}/x.pdf")
    assert web.requests == []
    assert extracted(web, f"https://{host}/x.pdf").status in ("failed", "blocked") and web.requests == []


@pytest.mark.parametrize("host, sent", [("münchen.example", "xn--mnchen-3ya.example"), ("a_b.example", "a_b.example"),
                                        ("A-1.Example", "a-1.example"), ("報告.example", "xn--4rrr4g.example")])
def test_honest_host_names_are_contacted_as_before(host, sent):
    web = Web({f"https://{sent}/x": page(article())})
    _, body, final_url, _ = fetcher(web).fetch(f"https://{host}/x")
    assert body == HTML and final_url == f"https://{host}/x"
    assert {r.headers["host"] for r in web.requests} == {sent}


def test_two_spellings_of_one_host_share_the_pause():
    clock = te.FakeClock()
    web = Web({"https://a.example/1": page(article()), "https://a.example/2": page(article())})
    f = te.fetcher_for(web, clock=clock)
    f.fetch("https://a.example/1")
    f.fetch("https://a\u3002example/2")
    assert all(gap == 1.0 for gap in clock.slept) and len(clock.slept) == len(web.requests) - 1


# ======================================================================
# 4. linear text functions that match what they matched before
# ======================================================================

BIG = 300_000
TEXTS = {
    "digits": lambda n: "1" * n, "digit comma": lambda n: "1," * (n // 2), "digit dash": lambda n: "1-" * (n // 2),
    "digit dot space": lambda n: "1. " * (n // 3), "open and spaces": lambda n: "<" + " " * n + "x",
    "many open and spaces": lambda n: ("<" + " " * 500) * (n // 501),
    "slash and spaces": lambda n: "<" + " " * (n // 2) + "/" + " " * (n // 2) + "x",
    "tag without end": lambda n: "<report_content " * (n // 16), "reports without end": lambda n: "<report " * (n // 8),
    "spaces": lambda n: "a" + " " * n + "b", "dot and spaces": lambda n: "a." + " " * n + "b",
    "year and spaces": lambda n: "2024" + " " * n + "x", "stops": lambda n: "\u3002" * n, "lines": lambda n: "\n" * n,
    "space lines": lambda n: " \n" * (n // 2), "brackets": lambda n: "（" * n,
    "months": lambda n: "january " * (n // 8), "words": lambda n: "ab 12 " * (n // 6),
    "marks": lambda n: "a" + "\u0301\u0316" * (n // 2),
    "table": lambda n: " ".join(f"{i * 7919 % 9999991:,}" for i in range(n // 9)),
    "part numbers": lambda n: " ".join(f"{i}-{i % 9 + 1}-{i % 7 + 1}" for i in range(n // 10)),
}
WORK = {
    "neutralize": lambda s: prompts.neutralize_tags(s), "fence": lambda s: newsletter._fence(s),
    "numbers": lambda s: summarize.numbers_in(s), "data": lambda s: summarize.data_numbers_in(s),
    "unsupported": lambda s: summarize.unsupported_numbers("成長 77%", s),
    "sentence": lambda s: review.find_source_sentence("77", s), "clean": lambda s: extract._clean(s),
    "storable": lambda s: fullreport.storable(s),
}


def every_text() -> dict[str, float]:
    """Seconds each function needs for each text."""
    took = {}
    for name, make in TEXTS.items():
        text = make(BIG)
        for work, function in WORK.items():
            started = time.perf_counter()
            function(text)
            took[f"{work}: {name}"] = time.perf_counter() - started
    return took


def test_300000_characters_of_anything_are_read_in_seconds():
    took = takes_at_most(60, "every_text")
    assert len(took) == len(TEXTS) * len(WORK)
    assert {name: round(s, 1) for name, s in took.items() if s > 5} == {}


# ---------- the same answers as before: the earlier expressions, kept here for comparison ----------

OLD_TAG = re.compile(r"<\s*/?\s*(?:report_content|source_text)(?![A-Za-z0-9_])[^>]*>", re.IGNORECASE)
OLD_REPORT_TAG = re.compile(r"<\s*/?\s*reports?(?![A-Za-z0-9_])[^>]*>", re.IGNORECASE)
OLD_COMPOUND = re.compile(r"\d+(?:[.,]\d+)*(?:-\d+(?:[.,]\d+)*)+")


def old_neutralize(text):
    return OLD_TAG.sub(lambda m: "[" + m.group(0).strip("<>").strip() + "]", text)


def old_fence(text):
    return OLD_REPORT_TAG.sub(lambda m: "[" + m.group(0).strip("<>").strip() + "]", old_neutralize(text))


def old_pieces(compound):
    parts = compound.replace(",", "").split("-")
    pieces = ["-".join(parts)] + ["-".join(parts[i:]) for i in range(1, len(parts) - 1)]
    if len(parts[0]) >= 3:
        pieces.append(parts[0])
    if re.fullmatch(r"(?:19|20)\d\d", parts[-1]):
        pieces.append(parts[-1])
    return pieces


def old_numbers_in(text):
    text = summarize._normalize(text)
    ids = [m.span() for m in OLD_COMPOUND.finditer(text) if summarize.is_identifier(m.group())]
    found = []

    def add(token):
        token = token.replace(",", "")
        if token not in found:
            found.append(token)
    for m in re.finditer(r"\d+(?:[.,]\d+)*", text):
        span = next(((s, e) for s, e in ids if s <= m.start() < e), None)
        if span is None:
            add(m.group())
        elif m.start() == span[0]:
            for piece in old_pieces(text[span[0]:span[1]]):
                add(piece)
    return found


def old_data_numbers_in(text):
    """As it was, with the two loops over all spans and over all found numbers."""
    text = summarize._normalize(text)
    spans = [m.span() for rx in summarize._DATE_RES for m in rx.finditer(text)]
    spans += [m.span() for m in OLD_COMPOUND.finditer(text) if summarize.is_identifier(m.group())]
    found = []
    for m in re.finditer(r"\d+(?:[.,]\d+)*", text):
        start, end = m.span()
        token = m.group().replace(",", "")
        if any(s <= start and end <= e for s, e in spans):
            continue
        before, after = text[max(0, start - 12):start], text[end:end + 16]
        money = summarize._CURRENCY_BEFORE.search(before) is not None
        if not money and (summarize._SKIP_BEFORE.search(before) or summarize._SKIP_AFTER.match(after)):
            continue
        if re.fullmatch(r"0\d+", token):
            continue
        is_year = re.fullmatch(r"(?:19|20)\d\d", token) is not None
        is_big = "," in m.group() or (token.isdigit() and int(token) >= 1000)
        if (money or summarize._UNIT_AFTER.match(after) or is_year or is_big) and token not in found:
            found.append(token)
    return found


def old_clean(text):
    text = text.replace("\r\n", "\n").replace("\x00", "")
    return re.sub(r"\n{3,}", "\n\n", re.sub(r"[ \t]+\n", "\n", text)).strip()


def samples(pieces, count: int, longest: int, seed: int):
    pick = random.Random(seed)
    for _ in range(count):
        yield "".join(pick.choice(pieces) for _ in range(pick.randint(1, longest)))


NUMBER_PIECES = ["1", "2", "0", "45", "2026", "19", "62443", "-", "-", ".", ",", ",", " ", " ", "4-1", "3.1", "–", "１",
                 "%", " million", "US$", "億", "年", "月", "日", "/", "May ", "第", " 章", "x", "CAGR ", "\n", "IEC "]
TAG_PIECES = ["<", "<", ">", "/", " ", "\n", "report_content", "source_text", "REPORT_CONTENT", "report", "reports", "_", "x",
              "1", " id=3", "\u3000", "[", "報告"]


def test_the_tags_are_neutralized_exactly_as_before():
    fixed = ["</report_content>", "< / report_content >", "<source_text x='1'>", "a < b > c", "<report_contents>",
             "<report_content", "<<report_content>>", "<report_content\n\n>", "< report_content / >tail", ""]
    for text in (*fixed, *samples(TAG_PIECES, 20_000, 12, 1)):
        assert prompts.neutralize_tags(text) == old_neutralize(text), repr(text)
        assert newsletter._fence(text) == old_fence(text), repr(text)


def test_numbers_are_read_exactly_as_before():
    fixed = ["62443-4-1", "2026-2034", "1,234.5-2", "4-1、4-2 與 62443-4-1 的 3 項要求", "1.2.3-4", "12-", "-12", "1--2",
             "１２-３", "0.5-1.5%", "60802-2026", "1,-2", "1.-2", "5-3,"]
    for text in (*fixed, *samples(NUMBER_PIECES, 20_000, 14, 2)):
        assert summarize.numbers_in(text) == old_numbers_in(text), repr(text)
        assert summarize.data_numbers_in(text) == old_data_numbers_in(text), repr(text)


def test_white_space_is_cleaned_exactly_as_before():
    for text in samples(["a", " ", " ", "\t", "\n", "\n", "\r\n", "\r", "\x00", "字", "\u3000"], 20_000, 14, 3):
        assert extract._clean(text) == old_clean(text), repr(text)


def test_an_id_with_hundreds_of_parts_does_not_repeat_itself_hundreds_of_times():
    parts = [str(i % 9 + 1) for i in range(5000)]
    pieces = summarize.identifier_pieces("-".join(parts))
    assert pieces[0] == "-".join(parts) and pieces[-1] == "-".join(parts[-2:]) and len(pieces) < 100
    short = "62443-1-2-3-4-5-6-7-8-9-10-11-12-13-14-2026"
    assert summarize.identifier_pieces(short) == old_pieces(short)


# ======================================================================
# 5. pages with absurd tags, pages that take too long
# ======================================================================

def attributes(n: int, value: str = "") -> bytes:
    return " ".join(f"x{i}{value}" for i in range(n)).encode()


ABSURD = {
    "names": b"<a " + attributes(40_000) + b">x</a>",
    "values": b"<a " + attributes(40_000, "=1") + b">x</a>",
    "quoted end of tag": b"<a " + attributes(40_000, "='>'") + b">x</a>",
    "slashes": b"<a/" + attributes(40_000).replace(b" ", b"/") + b">x</a>",
    "never closed": b"<a " + attributes(40_000),
    "behind a comment": b"<!-- <b x='--><a " + attributes(40_000) + b">x</a>",
    "inside a title": b"<title><script></title><a " + attributes(40_000) + b">x</a></script>",
    "quote after ==": b"<a x==\" " + attributes(40_000) + b" \">x</a>",
    "quote after an odd name": b"<a %=\"y z=\" k=\" " + attributes(40_000) + b" \">x</a>",
    "control character": b"<\x01a x=\x01\" " + attributes(40_000) + b">x</a>",
    "many big tags": (b"<a " + attributes(4000) + b">x</a>") * 30,
    "one long name": b"<a " + b"x" * 200_000 + b">x</a>",
    "tags in quotes": b"<a b='<a b=\"" * 100_000,
    "tag in tag": b"<a " * 400_000,
}


def whole(body: bytes) -> bytes:
    return b"<html><head><title>T</title></head><body>" + b"<p>" + te.BODY.encode() + b"</p>" + body + b"</body></html>"


def read_absurd_pages() -> dict:
    """{page: (seconds, outcome of the extract step, links, form)}"""
    settings = load_fullreport_settings()
    found = {}
    for name, part in ABSURD.items():
        body = whole(part)
        started = time.perf_counter()
        out = extracted(Web({PAGE: lambda body=body: httpx.Response(200, content=body, headers={
            "content-type": "text/html"})}), max_download_mb=5)
        links, form = extract.find_report_links(body, PAGE, settings), extract.detect_form(body, settings)
        found[name] = (time.perf_counter() - started, (out.status, out.reason), links, form)
    return found


def test_a_page_with_an_absurd_tag_is_refused_before_it_is_parsed():
    found = takes_at_most(60, "read_absurd_pages")
    assert found.keys() == ABSURD.keys()
    for name, (seconds, (status, reason), links, form) in found.items():
        assert status == "failed" and reason.startswith("page refused: "), (name, reason)
        assert not extract.is_retryable(reason)
        assert links == [] and form is None, name
        assert seconds < 8, (name, seconds)


def test_the_check_comes_before_every_parser(monkeypatch):
    import htmldate
    import lxml.etree
    import trafilatura

    def parser(*_a, **_k):
        raise AssertionError("the page reached a parser")
    monkeypatch.setattr(trafilatura, "bare_extraction", parser)
    monkeypatch.setattr(htmldate, "find_date", parser)
    monkeypatch.setattr(lxml.etree, "fromstring", parser)
    body = whole(ABSURD["names"])
    with pytest.raises(extract.PageRefused):
        extract.parse_html(body, PAGE, te.TODAY)
    with pytest.raises(extract.PageRefused):
        extract._html_tree(body)
    # what the text library would unpack or decode by itself is looked at as it will be parsed
    for hidden in (gzip.compress(body), body.decode().encode("utf-16"), zlib.compress(body)):
        with pytest.raises(extract.PageRefused):
            extract.parse_html(hidden, PAGE, te.TODAY)


HONEST = {
    "inline image": b"<img alt='plan' src='data:image/png;base64," + b"iVBORw0KGgo/" * 30_000 + b"'>",
    "drawing": b"<svg viewBox='0 0 9 9'><path d=\"" + b"M10.5 22,1 L3 4 " * 20_000 + b"\"/></svg>",
    "json in an attribute": b"<div data-state='{\"html\": \"<p class=a>x</p> a > b\", \"n\": ["
                            + b"1, 2, " * 20_000 + b"0]}'></div>",
    "script": b"<script>for(var i=0;i<n;i++){if(a<b&&c>d){x='<a href=\"'+u+'\">'}}" + (b"var k=i<n?1:2;f(k<<2);" * 40 + b"if(k>2)k=0;") * 200
              + b"</script>",
    "script data": b"<script type='application/json'>{\"a\": \"x <b and then " + b"plain words of a long text. " * 500
                   + b"\"}</script>",
    "comment": b"<!-- <div class='old'> it's gone --><!-- a < b -->",
    "odd quotes": b"<p title=it's>one</p><a href=/x\">two</a><p class=''\"\">three</p><a = b>four</a>",
    "web component": b"<my-app @click=\"go('a > b')\" :items=\"[1, 2]\" #ref *ngIf=\"a < b\" [x]=\"y\">five</my-app>",
    "300 attributes": b"<div " + attributes(300, "='v'") + b">six</div>",
    "text": "a < b, 5 <c> 6 << 7 </ p> <3 報告 < 下載".encode(),
}


@pytest.mark.parametrize("name", list(HONEST))
def test_an_honest_page_passes_the_check(name, frs):
    body = whole(HONEST[name] + b'<a href="/files/report.pdf">Download</a>')
    assert extract.page_problem(body.decode()) is None
    out = extract.parse_html(body, PAGE, te.TODAY)
    assert out.status == "ok" and "Industrial Ethernet adoption" in out.text
    assert [x["url"] for x in extract.find_report_links(body, PAGE, frs)] == [f"{SITE}/files/report.pdf"]


@pytest.mark.parametrize("charset", ["utf-8", "big5", "shift_jis", "utf-16"])
def test_a_page_in_another_charset_is_read_as_before(charset):
    sentence = "工業乙太網路市場持續成長。" if charset != "shift_jis" else \
        "産業用イーサネット市場は成長しています。"
    text = f"<html><head><meta charset='{charset}'><title>T</title></head><body><article>" \
           + f"<p>{sentence * 20}</p>" * 3 + "</article></body></html>"
    assert sentence in extract.parse_html(text.encode(charset), PAGE, te.TODAY).text


def test_the_check_of_a_large_honest_page_takes_no_time():
    row = ("<tr class='row odd' data-id='{0}'><td><a href='/p/{0}?x=1&y=2' title=\"Report {0}\">Report {0}</a></td>"
           "<td>1 < 2</td></tr>")
    text = "<table>" + "".join(row.format(i) for i in range(20_000)) + "</table>"
    started = time.perf_counter()
    assert extract.page_problem(text) is None
    assert time.perf_counter() - started < 5                # generous: a fraction of a second


def test_text_that_looks_like_an_address_is_never_downloaded(monkeypatch):
    """htmldate takes a string that starts with http for a page to download, past every check of the fetcher."""
    import htmldate.utils

    monkeypatch.setattr(htmldate.utils, "fetch_url", lambda url: pytest.fail(f"downloaded {url}"))
    body = "http://169.254.169.254/latest/meta-data/".encode()
    for content in (body, body.decode().encode("utf-16"), gzip.compress(body)):
        extracted(Web({PAGE: lambda content=content: httpx.Response(200, content=content,
                                                                    headers={"content-type": "text/html"})}))


# 480 KB; the text library needs minutes for it (it looks for the next real paragraph again for each tiny one)
SLOW_PAGE = whole(b"<article><p>" + te.BODY.encode() + b"</p></article>" + b"<p>a</p>" * 60_000)


def test_a_page_that_takes_too_long_is_stopped(monkeypatch):
    monkeypatch.setattr(extract, "MAX_PARSE_HTML_SECONDS", 4)
    started = time.perf_counter()
    out = extracted(Web({PAGE: lambda: httpx.Response(200, content=SLOW_PAGE, headers={"content-type": "text/html"})}))
    assert out.status == "failed" and out.reason == "page refused: reading it took longer than 4s, stopped"
    assert time.perf_counter() - started < 30


def test_a_large_honest_page_is_read_the_same_way_in_the_child_process(monkeypatch):
    body = whole(b"".join(b"<div><h2>Part %d</h2><p>Switches of part %d are compared in this report.</p></div>" % (i, i)
                          for i in range(2000)))
    children = []
    real = extract._run_child
    monkeypatch.setattr(extract, "_run_child", lambda *a: children.append(1) or real(*a))
    route = {PAGE: lambda: httpx.Response(200, content=body, headers={"content-type": "text/html"})}
    out = extracted(Web(route))
    assert len(children) == 1 and out == extract.parse_html(body, PAGE, te.TODAY)
    assert "Switches of part 1999 are compared" in out.text
    extracted(Web({PAGE: page(article())}))
    assert len(children) == 1                               # a normal page needs no process of its own


def test_a_huge_page_is_read_up_to_the_limit_and_says_so(engine, monkeypatch):
    monkeypatch.setattr(extract, "MAX_PARSE_HTML_BYTES", 3000)
    body = whole(b"<p>" + "報告 ".encode() * 3000 + b"</p><p>THE-END</p>")
    web = Web({PAGE: lambda: httpx.Response(200, content=body, headers={"content-type": "text/html"})})
    rid = add_report(engine, links=None, extract_status=None, extracted_text=None, final_url=None)
    extract.run_extract(engine=engine, fetcher=fetcher(web), today=te.TODAY, run_id="big")
    r = get(engine, rid)
    assert r.extract_status == "ok" and "Industrial Ethernet" in r.extracted_text and "THE-END" not in r.extracted_text
    assert "\ufffd" not in r.extracted_text and r.extract_error is None
    [row] = rows(engine, "extract", "big")
    assert "only the first" in row.reason


def scan_nested_pages() -> dict[str, float]:
    settings = load_fullreport_settings()
    nested = b"".join(b"<div><button><a href=/%d>" % i for i in range(100))
    took = {}
    for name, body in {"nested": nested + b"<b></b>" * 280_000,
                       "objects": b"<object><button>" * 80 + b"a<i></i>" * 250_000,
                       "forms": b"<div><form><input type=email name=email>" * 120 + b"<br>" * 490_000}.items():
        for function in (extract.find_report_links, extract.detect_form):
            started = time.perf_counter()
            function(body, *([PAGE] if function is extract.find_report_links else []), settings)
            took[f"{name} {function.__name__}"] = round(time.perf_counter() - started, 1)
    return took


def test_nested_elements_are_not_read_over_and_over():
    took = takes_at_most(60, "scan_nested_pages")
    assert {name: s for name, s in took.items() if s > 5} == {}


def test_the_text_of_a_link_is_the_one_it_was():
    from lxml import etree

    source = ('<div><a id="1">Get <b>the <i>white</i> paper</b> now<script>var x="no"</script> please</a> tail'
              '<a id="2"><style>.a{}</style><!-- c -->下載&nbsp;白皮書<br>PDF &amp; more</a><a id="3"></a>'
              '<a id="4"><span><script>1</script>a</span>b<em></em>c</a></div>')
    tree = extract._html_tree(source.encode())
    for a in tree.iter("a"):
        expected = a.xpath(".//text()[not(ancestor::script or ancestor::style)]")
        assert extract._TextBudget().text_of(a) == " ".join("".join(expected).split())
    assert extract._TextBudget().text_of(next(tree.iter("a"))) == "Get the white paper now please"
    assert etree.LIBXML_VERSION >= (2, 11)


def test_the_full_report_step_names_a_download_page_it_refused(engine, frs, pdf_dir):
    landing, good = f"{SITE}/get", f"{SITE}/files/ot-security.pdf"
    web = Web({landing: lambda: httpx.Response(200, content=whole(ABSURD["names"]), headers={"content-type": "text/html"}),
               good: pdf(pdf_bytes())})
    rid = add_report(engine, links=[link(landing, "page")])
    run(engine, web, frs)
    r = get(engine, rid)
    assert r.report_access == "failed" and r.report_error.startswith("網頁無法讀取（") and landing in r.report_error
    assert not fullreport.is_retryable(r.report_error)


# ======================================================================
# 6. addresses: passwords, malformed, signed, internal
# ======================================================================

SECRET = "https://bob:hunter2@cdn.example/mid"


def test_a_password_is_never_sent_at_any_hop(engine):
    web = Web({PAGE: redirect(SECRET), "https://cdn.example/mid": redirect(PDF_URL), PDF_URL: pdf(pdf_bytes())})
    with pytest.raises(extract.CredentialsInUrl) as refused:
        fetcher(web).fetch(PAGE)
    assert "hunter2" not in str(refused.value) and "bob" not in str(refused.value)
    assert web.hosts() == {"vendor.example"} and all("authorization" not in r.headers for r in web.requests)
    rid = add_report(engine, links=None, extract_status=None, extracted_text=None, final_url=None)
    extract.run_extract(engine=engine, fetcher=fetcher(web), today=te.TODAY, run_id="x")
    r = get(engine, rid)
    assert r.extract_status == "blocked" and "user name or password" in r.extract_error
    assert "hunter2" not in f"{r.extract_error} {r.final_url}"


def test_a_robots_txt_that_redirects_to_an_address_with_a_password_is_not_followed():
    web = RobotsWeb({PAGE: page(article())}, redirect(SECRET))
    assert extracted(web).status == "blocked" and web.hosts() == {"vendor.example"}


def test_the_password_of_a_reports_own_address_is_neither_sent_nor_logged(engine):
    web = Web({})
    add_report(engine, SECRET, links=None, extract_status=None, extracted_text=None, final_url=None)
    extract.run_extract(engine=engine, fetcher=fetcher(web), today=te.TODAY, run_id="x")
    assert web.requests == []
    assert all("hunter2" not in f"{row.reason} {row.error}" for row in rows(engine, "extract", "x"))


MALFORMED = ["https://vendor.example:99999/x.pdf", "https://vendor.example:port/x.pdf", "https://\uff47ii.tw/x.pdf",
             "https://[::1/x.pdf", "https://vendor..example/x.pdf", "https://" + "a" * 70 + ".example/x.pdf",
             "https://vendor.example/" + "a" * 2100 + ".pdf", "https://vendor.example/a\x07.pdf"]


@pytest.mark.parametrize("bad", MALFORMED)
def test_a_malformed_link_is_one_failed_attempt_and_the_next_one_is_tried(engine, frs, pdf_dir, bad):
    rid = add_report(engine, links=[link(bad), link()])
    web = Web({PDF_URL: pdf(pdf_bytes())})
    run(engine, web, dataclasses.replace(frs, max_connections_per_report=1))        # and it is not a connection
    assert get(engine, rid).report_access == "free" and web.fetched() == [PDF_URL]
    alone = add_report(engine, f"{SITE}/news/2", links=[link(bad)])
    run(engine, web, frs)
    r = get(engine, alone)
    assert r.report_access == "failed" and r.report_error.startswith("連結格式不正確：")
    assert not fullreport.is_retryable(r.report_error) and len(r.report_error) < 300


@pytest.mark.parametrize("target", ["https://vendor.example:99999/x.pdf", "https://[::1/x.pdf", "https://\uff47ii.tw/x.pdf"])
def test_a_redirect_to_a_malformed_address_is_a_failed_attempt_too(engine, frs, pdf_dir, target):
    good = f"{SITE}/files/ot-security.pdf"
    rid = add_report(engine, links=[link(), link(good)])
    to = lambda: httpx.Response(302, headers=[(b"location", target.encode())])       # noqa: E731
    run(engine, Web({PDF_URL: to, good: pdf(pdf_bytes())}), frs)
    assert get(engine, rid).report_access == "free"
    out = extracted(Web({PAGE: to}))
    assert out.status == "failed" and not extract.is_retryable(out.reason)


def test_a_long_address_behind_a_redirect_is_followed(engine, frs, pdf_dir):
    """File stores sign their addresses with well over 2,000 characters."""
    long = "https://files.example/r.pdf?X-Amz-Security-Token=" + "a" * 3000
    rid = add_report(engine, links=[link()])
    run(engine, Web({PDF_URL: redirect(long), long: pdf(pdf_bytes())}), frs)
    assert get(engine, rid).report_access == "free"


SIGNED = ["https://files.example/r.pdf?X-Amz-Signature=T0KEN&X-Amz-Date=1", "https://files.example/r.pdf?a=1&sig=T0KEN",
          "https://files.example/r.pdf?Expires=1&Signature=T0KEN&Key-Pair-Id=K", "https://files.example/r.pdf?token=T0KEN",
          "https://files.example/r.pdf?X-Goog-Signature=T0KEN", "https://files.example/r.pdf?hdnea=exp=1~hmac=T0KEN",
          "https://files.example/r.pdf?access_token=T0KEN#page=2", "https://files.example/r.pdf?u=1&%73ig=T0KEN"]


def everything_stored(engine, rid) -> str:
    r = get(engine, rid)
    logged = " ".join(f"{row.reason} {row.error} {row.reason_params}" for row in db.recent_activity(500, engine=engine))
    return f"{r.access_evidence} {r.report_error} {r.pdf_url} {r.final_url} {r.extract_error} {logged}"


@pytest.mark.parametrize("signed", SIGNED)
def test_a_temporary_token_is_never_shown_or_stored(engine, frs, pdf_dir, signed):
    sent = str(httpx.URL(signed))
    behind = {PDF_URL: redirect(signed), sent: pdf(pdf_bytes()), signed: pdf(pdf_bytes())}
    rid = add_report(engine, links=[link()])
    run(engine, Web(behind), frs)
    r = get(engine, rid)
    assert r.report_access == "free" and r.pdf_url == PDF_URL                       # the address before the redirect
    assert "T0KEN" not in everything_stored(engine, rid)
    direct = add_report(engine, f"{SITE}/news/2", links=[link(signed)])
    run(engine, Web(behind), frs)
    assert get(engine, direct).pdf_url == "https://files.example/r.pdf"
    assert "T0KEN" not in everything_stored(engine, direct)
    refused = add_report(engine, f"{SITE}/news/3", links=[link()])
    run(engine, Web({PDF_URL: redirect(signed)}), frs)                              # 404 at the signed address
    assert "HTTP 404" in get(engine, refused).report_error and "T0KEN" not in everything_stored(engine, refused)


def test_a_signed_landing_page_is_named_without_its_token(engine, frs, pdf_dir):
    landing = f"{SITE}/get?token=T0KEN"
    form = '<script src="//x/mktoforms2.js"></script><button>Download now</button>'
    for body in (form, "<p>nothing here</p>"):
        rid = add_report(engine, f"{SITE}/news/{len(body)}", links=[link(landing, "page")])
        run(engine, Web({landing: page(article(body))}), frs)
        assert f"{SITE}/get" in get(engine, rid).access_evidence and "T0KEN" not in everything_stored(engine, rid)


def test_the_extract_step_keeps_the_address_before_a_signed_redirect(engine):
    signed = "https://files.example/r.pdf?X-Amz-Signature=T0KEN"
    rid = add_report(engine, links=None, extract_status=None, extracted_text=None, final_url=None)
    gone = add_report(engine, f"{SITE}/gone", links=None, extract_status=None, extracted_text=None, final_url=None)
    web = Web({PAGE: redirect(signed), signed: pdf(pdf_bytes()), f"{SITE}/gone": redirect(signed + "X")})
    extract.run_extract(engine=engine, fetcher=fetcher(web), today=te.TODAY, run_id="x")
    r = get(engine, rid)
    assert r.extract_status == "ok" and r.final_url == PAGE
    assert json.loads(r.report_links) == [{"url": PAGE, "text": "", "kind": "pdf"}]
    assert get(engine, gone).extract_status == "failed" and get(engine, gone).final_url == f"{SITE}/gone"
    assert "T0KEN" not in everything_stored(engine, rid) + everything_stored(engine, gone)


def test_a_reports_own_address_keeps_the_parameters_it_needs(engine):
    own = f"{SITE}/article?token=4711"                      # not a redirect: the link must go on working
    rid = add_report(engine, own, links=None, extract_status=None, extracted_text=None, final_url=None)
    extract.run_extract(engine=engine, fetcher=fetcher(Web({own: page(article())})), today=te.TODAY, run_id="x")
    assert get(engine, rid).final_url == own and "4711" not in rows(engine, "extract", "x")[0].reason


@pytest.mark.parametrize("url", ["https://vendor.example/r.pdf", "https://vendor.example/r.pdf?id=3&lang=en#page=2",
                                 "https://vendor.example/r.pdf?design=1&signal=2&v=3", "https://münchen.example/ä?q=ü"])
def test_an_ordinary_address_is_shown_as_it_is(url):
    assert extract.display_url(url) == url and extract.stored_url(PAGE, url) == url


def test_the_reason_for_an_internal_address_names_the_host_and_not_the_address():
    def resolver(host, port, **_):
        return [(None, None, None, "", ("10.20.30.40", port))]
    client = httpx.Client(transport=httpx.MockTransport(Web({}).handler))
    out = extract.extract_url("http://intranet.example/x", extract.PoliteFetcher(te.SETTINGS, client, resolver=resolver),
                              te.TODAY)
    assert out.status == "blocked" and "internal address" in out.reason and "intranet.example" in out.reason
    assert "10.20.30.40" not in out.reason
    with pytest.raises(extract.UnsafeAddress) as refused:
        extract.PinnedBackend(resolver, httpcore.SyncBackend()).connect_tcp("intranet.example", 80)
    assert "10.20.30.40" not in str(refused.value)


# ======================================================================
# 7. the text of a PDF before it is stored
# ======================================================================

def test_absurd_runs_are_shortened_before_a_text_is_stored():
    assert fullreport.storable("a" + " " * 30_000 + "b") == "a" + " " * 100 + "b"
    assert fullreport.storable("a" + " \t\u3000" * 9000 + "\nb") == "a" + (" \t\u3000" * 34)[:100] + "\nb"
    assert fullreport.storable("x" + "7" * 30_000 + "y") == "x" + "7" * 40 + "y"


def test_an_honest_text_is_stored_as_it_is():
    text = ("Item" + " " * 100 + "12\n" + "9" * 40 + " units\n\n" + "a b " * 500 + "\n" * 5 + "1,234,567.89 " * 50
            + "1" * 39 + "." + "2" * 39)
    assert fullreport.storable(text) == text
