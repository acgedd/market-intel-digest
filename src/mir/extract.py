"""Extract step: download each new report and store its plain text.

For every report with status "new" that has not been extracted yet:

1. Restricted sites (config/extract.toml, paid or redistribution-limited
   reports) are never contacted: only the link and the search snippet are
   kept -> extract_status "restricted".
2. robots.txt is checked first (cached per site). Disallowed -> "blocked".
   Following RFC 9309: robots.txt 4xx = no rules; 5xx = treat as disallowed.
3. Download with httpx: clear User-Agent, at least min_interval_seconds
   between two requests to the same site (robots.txt included), redirects
   followed by hand so every hop is checked against steps 1 and 2.
   HTTP 401/402 -> "restricted"; HTTP 403 -> "blocked"; other errors -> "failed".
   SSRF guard: before every request (redirect hops and robots.txt included)
   only http/https is allowed and the host must resolve to public IPs only;
   otherwise "blocked" ("internal address"); so is an address with a user name
   or password. The check is repeated at
   connect time: the socket connects to an IP that was resolved and vetted in
   the same step (PinnedBackend), so DNS rebinding between check and connect
   cannot reach an internal address. Host header and TLS SNI keep the name.
4. HTML -> trafilatura (text, site name, publish date; htmldate as fallback).
           A page with an absurd tag is refused before it is parsed (page_problem);
           a very large one is parsed in a separate process with a time limit.
   PDF  -> pypdf, in memory only (the file is never saved), in a separate
   process with limits from config/extract.toml: max pages, parse time,
   decompressed size per stream (stops decompression bombs) and, on Linux,
   memory (RLIMIT_AS). Over a limit -> "failed" with the reason. Download
   size is capped by max_download_mb, before and after decompression (one layer
   of gzip is read, nothing else), the time one report's fetch may take as a whole
   (redirects and robots.txt included) by max_download_seconds (a timeout like any other).
5. Store text (full, not truncated), publisher, publish date, final URL and
   extraction time. An address signed for a short time is stored as the one before
   the redirect to it. Anything that goes wrong is stored in extract_error and
   logged; nothing is skipped silently.
6. Full reports: for an HTML page the links that may lead to the full report
   (find_report_links) and what looks like a form (detect_form) are stored too
   (reports.report_links, reports.form_fields); a report whose own URL is a PDF
   lists itself. Nothing is downloaded for them here: the full-report step
   (fullreport.py) does that later, only for relevant Full Reports.

The date window check is not done here: filter.check_dates runs next.

Every report writes one activity_log row (step "extract"); failed ones have
status "error". The run ends with one "extract_run" row.

Retry (--retry-failed / run_extract(retry_failed=True, max_retries=3)): only failed
reports whose reason is a timeout, a network error or HTTP 5xx (is_retryable), at
most max_retries times after the first failure. The last failed retry sets
extract_gave_up (permanent failure); it is never selected again.

Run: python -m mir.extract                    (all new, not yet extracted)
     python -m mir.extract --ids 3,7 --retry-failed
"""

from __future__ import annotations

import argparse
import io
import ipaddress
import json
import multiprocessing
import os
import re
import socket
import sys
import time
import zlib
from collections import Counter
from contextvars import ContextVar
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from functools import lru_cache
from itertools import islice
from urllib.parse import unquote, urldefrag, urljoin, urlsplit
from urllib.robotparser import RobotFileParser

import httpcore
import httpx
from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session

from mir.db import (EXTRACT_BLOCKED, EXTRACT_FAILED, EXTRACT_OK, EXTRACT_RESTRICTED, Report,
                    get_engine, init_db, log_activity, new_run_id)
from mir.settings import (ExtractSettings, FullReportSettings, SettingsError, domain_matches, load_extract_settings,
                          load_fullreport_settings)
from mir.title_match import file_names_report, link_scorer, names_another_document, url_words

STEP = "extract"
MAX_REDIRECTS = 5
ACCEPT = "text/html,application/xhtml+xml,application/pdf;q=0.9,text/plain;q=0.8,*/*;q=0.5"


@dataclass
class Outcome:
    status: str                         # one of EXTRACT_STATUSES
    reason: str = ""                    # why it is not "ok"
    text: str | None = None
    publisher: str | None = None
    published_at: date | None = None
    date_source: str | None = None      # where the date came from
    title: str | None = None
    final_url: str | None = None
    content_type: str | None = None     # "html" / "pdf" / "text"
    pages: int | None = None            # PDF only: number of pages
    report_links: list[dict] | None = None   # candidate links to the full report; None = the page was not looked at
    form: dict | None = None            # detect_form() of an HTML page


_OTHER_DOTS = str.maketrans("。．｡", "...")       # what a browser also reads as the dot of a host name


def _host(url: str) -> str:
    """The host of a URL without "www." and without the trailing dot of a fully written name ("a.com." is a.com)."""
    host = (urlsplit(url).hostname or "").translate(_OTHER_DOTS)
    return host.lower().rstrip(".").removeprefix("www.")


class UnsafeAddress(Exception):
    """URL points to a non-public address (SSRF guard) or uses a scheme other than http(s)."""


class DownloadTooLarge(ValueError):
    """The answer is larger than max_download_mb; the download was refused or stopped."""


class FetchRefused(ValueError):
    """An address or an answer this program does not deal with. It would be the same next time: not worth a retry."""


class CredentialsInUrl(FetchRefused):
    """The address holds a user name or password: never sent, and `url` is the address without them."""

    def __init__(self, url: str):
        self.url = display_url(url)
        super().__init__(f"address with a user name or password, not contacted: {self.url}")


class MalformedUrl(FetchRefused):
    """An address that cannot be requested. The message never repeats the address."""


class RestrictedSite(FetchRefused):
    """The address is on a site of the restricted list."""

    def __init__(self, host: str):
        self.host = host
        super().__init__(f"restricted site ({host}): link and snippet only")


class UnsupportedEncoding(FetchRefused):
    """The answer is compressed in a way that is not read here (or more than once)."""

    def __init__(self, encoding: str):
        self.encoding = "".join(c if c.isprintable() else "?" for c in encoding)[:60]
        super().__init__(f"unsupported Content-Encoding: {self.encoding}")


class PageRefused(FetchRefused):
    """An HTML page built so that reading it would take minutes."""

    def __init__(self, problem: str):
        self.problem = problem
        super().__init__(f"page refused: {problem}")


class DownloadTooSlow(httpx.ReadTimeout):
    """One fetch took longer than max_download_seconds as a whole; it was stopped."""

    def __init__(self, seconds: float):
        super().__init__(f"download took longer than {seconds:g}s in all, stopped")
        self.seconds = seconds


def timeout_seconds_of(exc: httpx.TimeoutException, settings: ExtractSettings) -> float:
    """The limit a timeout ran into: of the whole fetch, or of one wait."""
    return exc.seconds if isinstance(exc, DownloadTooSlow) else settings.timeout_seconds


# ---------- addresses as they are stored and shown ----------

# Parameters that let anybody who has the address in (for a while): signatures of file stores, tokens, sessions.
_SECRET_PARAMETER = re.compile(
    r"signature|token|credential|secret|passw"
    r"|^(?:key|ticket|code|hash|sig|auth|jwt|hdnea|hdnts|hdntl|policy|key-pair-id|awsaccesskeyid|googleaccessid|api_?key|(?:j|php)?sess(?:ion)?id)$",
    re.IGNORECASE)


_SESSION_IN_PATH = re.compile(r";jsessionid=[^/?#;]*", re.IGNORECASE)


def _is_signed(url: str) -> bool:
    _, _, parameters = url.replace("#", "?", 1).partition("?")
    names = (part.partition("=")[0] for part in re.split(r"[?&;#]", unquote(parameters)))
    return any(_SECRET_PARAMETER.search(name) for name in names)


def display_url(url: str) -> str:
    """The address as it may be shown, logged and stored: without a user name or password, without a session id in
    its path, and without its parameters when one of them is a temporary key to the file. Any other address is
    returned as it is. Never raises."""
    scheme, separator, rest = url.partition("://")
    if separator:
        end = re.search(r"[/?#]", rest)
        netloc, tail = (rest[:end.start()], rest[end.start():]) if end else (rest, "")
        if "@" in netloc:
            url = scheme + separator + netloc.rpartition("@")[2] + tail
    url = _SESSION_IN_PATH.sub("", url)
    return re.split(r"[?#]", url, maxsplit=1)[0] if _is_signed(url) else url


def stored_url(asked: str, final: str) -> str:
    """Where something came from: the address after redirects, or the one that was asked for when the last one is
    signed for a short time (it would not work tomorrow) or holds a password."""
    return final if display_url(final) == final else asked


# ---------- one deadline for a whole fetch ----------

class _Deadline:
    """The time one fetch() may take as a whole: redirects, robots.txt, connecting and reading together."""

    def __init__(self, seconds: float, clock):
        self.seconds, self._clock = seconds, clock
        self._stop_at = clock() + seconds

    def left(self) -> float:
        return self._stop_at - self._clock()

    def extend(self, seconds: float) -> None:
        self._stop_at += seconds

    def check(self) -> None:
        if self.left() <= 0:
            raise DownloadTooSlow(self.seconds)

    def run(self, call, timeout: float | None):
        """call(timeout) with no more time than is left."""
        self.check()
        left = self.left()
        if timeout is not None and timeout <= left:
            return call(timeout)
        try:
            return call(left)
        except httpcore.TimeoutException as exc:
            raise DownloadTooSlow(self.seconds) from exc


# The deadline of the fetch that is running. The sockets below look it up at every step, because the HTTP library
# gives each read a fresh timeout: a server that sends one byte at a time would never run into it.
_DEADLINE: ContextVar[_Deadline | None] = ContextVar("fetch_deadline", default=None)


def _within_deadline(call, timeout: float | None):
    deadline = _DEADLINE.get()
    return call(timeout) if deadline is None else deadline.run(call, timeout)


class _DeadlineStream(httpcore.NetworkStream):
    """A connection whose every read, write and TLS handshake is held by the deadline of the running fetch."""

    def __init__(self, inner: httpcore.NetworkStream):
        self._inner = inner

    def read(self, max_bytes, timeout=None):
        return _within_deadline(lambda t: self._inner.read(max_bytes, timeout=t), timeout)

    def write(self, buffer, timeout=None):
        return _within_deadline(lambda t: self._inner.write(buffer, timeout=t), timeout)

    def start_tls(self, ssl_context, server_hostname=None, timeout=None):
        return _DeadlineStream(_within_deadline(
            lambda t: self._inner.start_tls(ssl_context, server_hostname=server_hostname, timeout=t), timeout))

    def close(self):
        self._inner.close()

    def get_extra_info(self, info):
        return self._inner.get_extra_info(info)


# ---------- what an answer may be compressed with ----------

# Labels some servers send although nothing is compressed, and the ways to compress that are not read here. Any other
# label (aws-chunked, pdf) is no compression at all: the body itself then has to show that it can be read.
_NOT_COMPRESSED = {"", "identity", "none", "binary", "utf-8", "utf8"}
_GZIP = {"gzip", "x-gzip"}
_OTHER_COMPRESSIONS = {"br", "zstd", "deflate", "compress", "x-compress", "exi", "pack200-gzip", "dcb", "dcz", "lzma",
                       "xz", "bzip2", "lz4", "snappy"}
_READABLE_STARTS = (b"%PDF-", b"<", b"\xef\xbb\xbf", b"\xff\xfe", b"\xfe\xff")      # a PDF, a page, a byte order mark
MAX_GZIP_MEMBERS = 10_000


def _codings(response: httpx.Response) -> list[str]:
    named = response.headers.get("content-encoding", "")
    return [c for c in (part.strip().lower() for part in named.split(",")) if c not in _NOT_COMPRESSED]


def _is_gzip(response: httpx.Response) -> bool:
    """True for exactly one layer of gzip, False for an answer that is not compressed; another compression, or more
    than one, raises UnsupportedEncoding."""
    codings = [c for c in _codings(response) if c in _GZIP or c in _OTHER_COMPRESSIONS]
    if len(codings) > 1 or any(c in _OTHER_COMPRESSIONS for c in codings):
        raise UnsupportedEncoding(response.headers.get("content-encoding", ""))
    return bool(codings)


def _check_label(response: httpx.Response, body: bytes) -> None:
    """An answer with a label nobody knows is taken as it is when it begins like a PDF or a page."""
    unknown = [c for c in _codings(response) if c not in _GZIP and c not in _OTHER_COMPRESSIONS]
    if unknown and body and not body[:100].lstrip().startswith(_READABLE_STARTS):
        raise UnsupportedEncoding(response.headers.get("content-encoding", ""))


class _Gunzip:
    """Gzip data, decoded piece by piece into at most max_bytes. Several members one after the other are
    one text (RFC 1952); what follows the last member and is not another one is ignored, as gzip itself does."""

    def __init__(self, max_bytes: int, too_large):
        self._max, self._too_large = max_bytes, too_large
        self._decoder = None
        self._members = self._size = self._member_size = 0
        self._ended = False
        self._out = bytearray()         # one buffer: a list of two-byte pieces would cost twenty times their size

    def feed(self, data: bytes) -> None:
        while data and not self._ended:
            if self._decoder is None:
                if self._members:
                    data = data.lstrip(b"\0")
                    if not data:
                        return
                if self._members >= MAX_GZIP_MEMBERS:
                    raise UnsupportedEncoding(f"gzip in more than {MAX_GZIP_MEMBERS} parts")
                self._decoder, self._member_size = zlib.decompressobj(zlib.MAX_WBITS | 16), 0
                self._members += 1
            try:
                piece = self._decoder.decompress(data, self._max - self._size + 1)
            except zlib.error as exc:
                if self._is_trailing_garbage():
                    self._ended = True
                    return
                raise httpx.DecodingError(f"broken gzip data: {exc}") from exc
            self._size += len(piece)
            self._member_size += len(piece)
            if self._size > self._max:
                raise self._too_large()
            self._out.extend(piece)
            if self._decoder.eof:
                data, self._decoder = self._decoder.unused_data, None
            else:
                data = self._decoder.unconsumed_tail

    def _is_trailing_garbage(self) -> bool:
        return self._members > 1 and self._member_size == 0

    def finish(self) -> bytes:
        if self._decoder is not None and not self._ended and not self._is_trailing_garbage():
            raise httpx.RemoteProtocolError("the compressed answer ended before it was complete")
        return bytes(self._out)


GAVE_UP_NOTE = "（永久失敗：已重試 {n} 次）"
_RETRYABLE = re.compile(r"^(timeout after |network error: |HTTP 5\d\d\b)")


def is_retryable(reason: str | None) -> bool:
    """True for a failure that may go away by itself: timeout, network error, HTTP 5xx.

    Everything else (404, 403, robots, wrong content type, broken PDF, too little text)
    would fail the same way again.
    """
    return bool(reason and _RETRYABLE.match(reason))


# ---------- pinned DNS (anti DNS rebinding) ----------

_NAT64 = ipaddress.ip_network("64:ff9b::/96")      # a gateway turns these into the IPv4 address in their last 32 bits


def public_addresses(resolver, host: str, port: int) -> list[str]:
    """Resolve host and return its addresses; all of them must be public.

    Raises UnsafeAddress if any address is not public, socket.gaierror if DNS fails.
    """
    infos = resolver(host, port, proto=socket.IPPROTO_TCP)
    found: list[str] = []
    for info in infos:
        raw = str(info[4][0])
        ip = ipaddress.ip_address(raw.split("%")[0])
        if not ip.is_global or ip.is_multicast or (ip.version == 6 and ip in _NAT64):
            raise UnsafeAddress(f"{host} resolves to a non-public address; not contacted")
        if raw not in found:
            found.append(raw)
    return found


class PinnedBackend(httpcore.SyncBackend):
    """httpcore network backend that connects only to an IP it has just vetted.

    check_address() resolves a name and checks it, but the HTTP library would then resolve
    it again to connect; a hostile DNS server can answer a public address the first time and
    an internal one the second time. Here the name is resolved once, every answer must be
    public, and the socket connects to that exact IP. httpcore still gets the original
    host from the request, so the Host header and the TLS SNI/certificate check use the name.
    """

    def __init__(self, resolver, inner: httpcore.SyncBackend | None = None):
        self._resolver = resolver
        self._inner = inner or httpcore.SyncBackend()

    def connect_tcp(self, host, port, timeout=None, local_address=None, socket_options=None):
        try:
            addresses = public_addresses(self._resolver, host, port)
        except socket.gaierror as exc:
            raise httpcore.ConnectError(f"DNS lookup failed for {host}: {exc}") from exc
        if not addresses:
            raise httpcore.ConnectError(f"DNS lookup for {host} returned no address")
        last: Exception | None = None
        for ip in addresses:
            try:
                stream = _within_deadline(
                    lambda t, ip=ip: self._inner.connect_tcp(ip, port, timeout=t, local_address=local_address,
                                                             socket_options=socket_options), timeout)
            except (httpcore.ConnectError, httpcore.ConnectTimeout) as exc:
                last = exc  # try the next vetted address
            else:
                return _DeadlineStream(stream) if isinstance(stream, httpcore.NetworkStream) else stream
        raise last


def make_pinned_client(timeout: float, resolver, backend: httpcore.SyncBackend | None = None) -> httpx.Client:
    """httpx.Client whose connections go through PinnedBackend.

    httpx has no public option for a custom httpcore network backend, so this replaces
    the connection pool inside httpx.HTTPTransport (the private attribute _pool). The
    check below fails loudly if a future httpx changes that.
    """
    transport = httpx.HTTPTransport()
    old_pool = getattr(transport, "_pool", None)
    if not isinstance(old_pool, httpcore.ConnectionPool):
        raise RuntimeError("httpx.HTTPTransport no longer exposes an httpcore pool; pinned DNS is broken")
    old_pool.close()
    limits = httpx.Limits()
    transport._pool = httpcore.ConnectionPool(
        ssl_context=httpx.create_ssl_context(), max_connections=limits.max_connections,
        max_keepalive_connections=limits.max_keepalive_connections,
        keepalive_expiry=limits.keepalive_expiry, http1=True, http2=False, retries=0,
        network_backend=PinnedBackend(resolver, backend))
    return httpx.Client(transport=transport, timeout=timeout)


# ---------- polite HTTP ----------

MAX_URL_CHARS = 8000            # what common servers take; longer addresses are not requested
_HOST_NAME = re.compile(r"(?:[a-z0-9_-]{1,63}\.)*[a-z0-9_-]{1,63}\.*|[0-9a-f:.]*:[0-9a-f:.]*")


class PoliteFetcher:
    """httpx wrapper: User-Agent, robots.txt, per-site interval, size and time limit, manual redirects."""

    def __init__(self, settings: ExtractSettings, client: httpx.Client | None = None,
                 clock=time.monotonic, sleep=time.sleep, resolver=socket.getaddrinfo):
        self.settings = settings
        self.clock, self.sleep, self.resolver = clock, sleep, resolver
        # late-bound lookup: the pinned backend always uses the current self.resolver
        self.client = client or make_pinned_client(
            settings.timeout_seconds, lambda *a, **k: self.resolver(*a, **k))
        self._last_request: dict[str, float] = {}
        self._robots: dict[str, RobotFileParser | str] = {}  # parser, or reason it blocks all
        self.max_bytes = int(settings.max_download_mb * 1024 * 1024)

    def close(self) -> None:
        self.client.close()

    def _wait_turn(self, host: str) -> None:
        last = self._last_request.get(host)
        if last is not None:
            gap = self.settings.min_interval_seconds - (self.clock() - last)
            if gap > 0:
                self.sleep(gap)
                deadline = _DEADLINE.get()
                if deadline is not None:        # our own pause is not the server's time
                    deadline.extend(gap)
        self._last_request[host] = self.clock()

    def vet(self, url: str) -> httpx.URL:
        """The address as httpx will request it, or why it must not be requested: UnsafeAddress (not http/https, no
        host), CredentialsInUrl, MalformedUrl, RestrictedSite.

        urllib reads an address for the rules (robots.txt, restricted list), httpx for the connection. Where the
        two could see different hosts the address is refused, and the list is checked against the host that httpx
        contacts ("gii。tw" with an ideographic dot is gii.tw)."""
        if len(url) > MAX_URL_CHARS:
            raise MalformedUrl(f"address longer than {MAX_URL_CHARS} characters")
        try:
            parts = urlsplit(url)
            host = parts.hostname
        except ValueError:
            raise MalformedUrl("not a valid address") from None
        if parts.scheme not in ("http", "https"):
            raise UnsafeAddress(f"scheme '{parts.scheme}' not allowed")
        if "@" in parts.netloc:
            raise CredentialsInUrl(url)
        if not host:
            raise UnsafeAddress("URL has no host")
        try:
            port, target = parts.port, httpx.URL(url)
            contacted = target.raw_host.decode("ascii")
            expected = host if host.isascii() else httpx.URL(scheme="http", host=host).raw_host.decode("ascii")
        except (ValueError, httpx.InvalidURL):      # the text of the error may repeat a part of the address
            raise MalformedUrl("not a valid address (host name, port or characters)") from None
        default = 443 if parts.scheme == "https" else 80
        if contacted != expected or not _HOST_NAME.fullmatch(contacted) or (port or default) != (target.port or default):
            raise MalformedUrl("not a valid host name")
        if self.settings.is_restricted(contacted):
            raise RestrictedSite(contacted.rstrip(".").removeprefix("www."))
        return target

    def check_address(self, target: httpx.URL) -> None:
        """SSRF guard, run before every request (pages, redirects, robots.txt).

        Every address the host resolves to must be public (vet() has let only http/https pass).
        Search results and redirects come from the internet, and this runs on a
        server, so a link must never reach localhost, the LAN or cloud metadata.
        This is the early check (clear reason, no request); the connection itself is
        pinned to a freshly vetted IP by PinnedBackend, which closes the DNS rebinding gap.
        """
        host = target.raw_host.decode("ascii")
        try:
            public_addresses(self.resolver, host, target.port or (443 if target.scheme == "https" else 80))
        except (socket.gaierror, UnicodeError) as exc:
            raise httpx.ConnectError(f"DNS lookup failed for {host}: {exc}") from exc

    def _send(self, url: str) -> httpx.Response:
        """One GET (no redirects), streamed so large files can be refused early. The only way out of this class:
        every rule about an address is checked here, for pages, files, redirects and robots.txt alike."""
        target = self.vet(url)
        deadline = _DEADLINE.get()
        if deadline is not None:
            deadline.check()
        self.check_address(target)
        self._wait_turn(target.raw_host.decode("ascii").rstrip(".").removeprefix("www."))
        request = self.client.build_request(
            "GET", target, timeout=self.settings.timeout_seconds,
            headers={"User-Agent": self.settings.user_agent, "Accept": ACCEPT, "Accept-Encoding": "gzip"})
        try:
            response = self.client.send(request, stream=True, follow_redirects=False)
        except httpx.RemoteProtocolError as exc:
            if "location header" in str(exc):       # httpx reads the redirect target although it does not follow it
                raise MalformedUrl("redirect to an address that is not valid") from None
            raise
        if deadline is not None and deadline.left() <= 0:
            response.close()
            deadline.check()
        return response

    def _read(self, response: httpx.Response) -> bytes:
        """The whole body, decoded. Both what arrives and what it expands to stay under max_download_mb, and the
        time is checked for every piece that arrives (a compressed answer can stay empty as long as it likes)."""
        def too_large() -> DownloadTooLarge:
            return DownloadTooLarge(f"file larger than {self.settings.max_download_mb:g} MB, download stopped")

        gunzip = _Gunzip(self.max_bytes, too_large) if _is_gzip(response) else None
        declared = response.headers.get("content-length", "")
        if declared.isascii() and declared.isdigit() and int(declared[:20]) > self.max_bytes:
            raise DownloadTooLarge(f"file too large ({int(declared[:20]) / 1048576:.1f} MB > "
                                   f"{self.settings.max_download_mb:g} MB), not downloaded")
        deadline = _DEADLINE.get() or _Deadline(self.settings.max_download_seconds, self.clock)
        plain, size = bytearray(), 0
        for piece in response.stream:           # the bytes of the wire: httpx would undo any number of compressions
            deadline.check()
            size += len(piece)
            if size > self.max_bytes:
                raise too_large()
            if gunzip is None:
                plain.extend(piece)
            else:
                gunzip.feed(piece)
        body = bytes(plain) if gunzip is None else gunzip.finish()
        _check_label(response, body)
        return body

    def robots_check(self, url: str) -> str | None:
        """None if allowed; otherwise why it is blocked. Network errors propagate."""
        parts = urlsplit(url)
        origin = f"{parts.scheme}://{parts.netloc}"
        if origin not in self._robots:
            self._robots[origin] = self._load_robots(origin)
        rules = self._robots[origin]
        if isinstance(rules, str):
            return rules
        if not rules.can_fetch(self.settings.robots_agent, url):
            return f"robots.txt disallows {parts.path or '/'} for {self.settings.robots_agent}"
        return None

    def _load_robots(self, origin: str) -> RobotFileParser | str:
        url = origin + "/robots.txt"
        for _ in range(MAX_REDIRECTS + 1):
            try:
                response = self._send(url)
            except RestrictedSite as exc:       # only a redirect can lead there: fetch() has checked the site itself
                return f"robots.txt redirects to a restricted site ({exc.host}); treated as disallow all"
            try:
                if response.is_redirect and response.headers.get("location"):
                    url = _redirect_target(url, response)
                    continue
                if response.status_code >= 500:
                    return (f"robots.txt returned HTTP {response.status_code}; "
                            f"treated as disallow all (RFC 9309)")
                parser = RobotFileParser(origin + "/robots.txt")
                if response.status_code >= 400:
                    parser.parse([])  # no robots.txt = no rules
                else:
                    parser.parse(self._read(response).decode("utf-8", errors="replace").splitlines())
                return parser
            finally:
                response.close()
        return "robots.txt redirected too many times; treated as disallow all"

    def fetch(self, url: str) -> tuple[Outcome | None, bytes, str, str]:
        """Return (outcome if stopped early, body, final URL, content-type header).

        All of it together (redirects, robots.txt) may take max_download_seconds; then DownloadTooSlow."""
        token = _DEADLINE.set(_Deadline(self.settings.max_download_seconds, self.clock))
        try:
            return self._fetch(url)
        finally:
            _DEADLINE.reset(token)

    def _fetch(self, url: str) -> tuple[Outcome | None, bytes, str, str]:
        for _ in range(MAX_REDIRECTS + 1):
            try:
                self.vet(url)
            except RestrictedSite as exc:
                return Outcome(EXTRACT_RESTRICTED, str(exc), final_url=url), b"", url, ""
            blocked = self.robots_check(url)
            if blocked:
                return Outcome(EXTRACT_BLOCKED, blocked, final_url=url), b"", url, ""
            response = self._send(url)
            try:
                code = response.status_code
                if response.is_redirect and response.headers.get("location"):
                    url = _redirect_target(url, response)
                    continue
                if code in (401, 402):
                    return Outcome(EXTRACT_RESTRICTED, f"HTTP {code} (login or payment required)",
                                   final_url=url), b"", url, ""
                if code == 403:
                    return Outcome(EXTRACT_BLOCKED, "HTTP 403 (site refused access)",
                                   final_url=url), b"", url, ""
                if code >= 400:
                    return Outcome(EXTRACT_FAILED, f"HTTP {code}", final_url=url), b"", url, ""
                return None, self._read(response), url, response.headers.get("content-type", "")
            finally:
                response.close()
        return Outcome(EXTRACT_FAILED, f"more than {MAX_REDIRECTS} redirects", final_url=url), b"", url, ""


def _redirect_target(url: str, response: httpx.Response) -> str:
    try:
        return urljoin(url, response.headers["location"])
    except ValueError:
        raise MalformedUrl("redirect to an address that is not valid") from None


# ---------- parsing ----------

def _clean(text: str) -> str:
    text = text.replace("\r\n", "\n").replace("\x00", "")
    text = re.sub(r"(?<![ \t])[ \t]++\n", "\n", text)       # starts at the first space of a run only: linear
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def _to_date(value) -> date | None:
    if not value:
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


# ---------- is a page safe to parse ----------
#
# The HTML parser compares every attribute of a tag with all the others, so one tag with 40,000 attributes costs
# seconds and a tag of 2 MB minutes, inside C code that cannot be stopped. page_problem() finds such tags first, in
# time that grows with the length of the page only. It reads tags the way the parser does, for both tokenizers the
# parser library has had (2.11 and older; 2.14 and newer, which follows HTML5), and it looks at every "<letter"
# wherever it stands: what is a comment, a script or a quoted value for one reader can be a tag for the other.

MAX_PARSE_HTML_BYTES = 5 * 1024 * 1024      # of a page; the rest is not read (and the activity row says so)
MAX_PARSE_HTML_SECONDS = 60                 # for a page that is read in its own process
MAX_SUSPICIOUS_PAGE_SECONDS = 20            # for one whose absurd tag stands in a script or a comment (page_risk)
MAX_TAG_MARKUP_CHARS = 64 * 1024            # one tag without its quoted values (an inline image is a long value)
MAX_ATTRIBUTE_WORK = 50_000_000             # attributes of a tag x different ones, summed over the page: below 1 s
_LARGE_PAGE_CHARS = 1024 * 1024             # a page with more text or more tags than this gets its own process
_LARGE_PAGE_TAGS = 10_000

_WS = r"[ \t\n\r\f]"
_TAG_START = r"</?[A-Za-z_:.]"
_VALUE = (rf"(?:{_WS}*+=(?:{_WS}*+(?:\"[^\"]*+\"|'[^']*+'|[^ \t\n\r\f>\"'][^ \t\n\r\f>]*+))?+)?+")
_NAME_HTML5 = r"=[^ \t\n\r\f/>=]*+|[^ \t\n\r\f/>=]++"
_NAME_OLD = r"[A-Za-z_:.][A-Za-z0-9_:.-]*+"
_NOT_A_NAME_OLD = r"[^ \t\n\r\f>]++"                        # the older one skips to the next space
# For each tokenizer: one attribute (its name is group 1) and a whole tag (what follows its name is group 1).
_TOKENIZERS = [
    (re.compile(rf"({_NAME_HTML5}){_VALUE}"),
     re.compile(rf"{_TAG_START}[^ \t\n\r\f/>]*+((?:[ \t\n\r\f/]++|(?:{_NAME_HTML5}){_VALUE})*+)")),
    (re.compile(rf"({_NAME_OLD}){_VALUE}|{_NOT_A_NAME_OLD}"),
     re.compile(rf"{_TAG_START}[A-Za-z0-9_:.-]*+((?:{_WS}++|{_NAME_OLD}{_VALUE}|{_NOT_A_NAME_OLD})*+)")),
]
_ANY_TAG = re.compile(_TAG_START)
_QUOTED = re.compile(r"=[ \t\n\r\f]*+(?:\"[^\"]*+\"|'[^']*+')")
_SHORT_TAG_CHARS = 200                      # cannot hold enough attributes to matter


def page_problem(text: str) -> str | None:
    """Why this HTML must not be given to a parser, or None. Takes linear time."""
    work = 50 * len(text) + 5_000_000       # tags inside quoted values are read again: allowed, but not without end
    cost = 0
    for start in _ANY_TAG.finditer(text):
        for attribute, whole_tag in _TOKENIZERS:
            begin, end = whole_tag.match(text, start.start()).span(1)
            length = end - begin
            work -= length
            if work < 0:
                return "tags inside tags without end"
            if length <= _SHORT_TAG_CHARS:
                continue
            inside = text[begin:end]
            if length > MAX_TAG_MARKUP_CHARS:
                quoted = sum(m.end() - m.start() for m in _QUOTED.finditer(inside))
                if length - quoted > MAX_TAG_MARKUP_CHARS:
                    return f"a tag longer than {MAX_TAG_MARKUP_CHARS // 1024} KB"
            names = [m.group(1) for m in attribute.finditer(inside)]
            cost += len(names) * len(set(names))
            if cost > MAX_ATTRIBUTE_WORK:
                return "tags with an absurd number of attributes"
    return None


_RAW_TEXT = re.compile(r"<!--|<(script|style|title|textarea)(?=[ \t\n\r\f/>])", re.IGNORECASE)


def _without_raw_text(text: str) -> str:
    """The page without its comments and without what stands between <script> and </script> (style, title, textarea).
    One pass: whatever has no end stays."""
    out, done = [], 0
    while (m := _RAW_TEXT.search(text, done)):
        if m.group(1) is None:
            begin, end = m.start(), text.find("-->", m.end())
            end = end + 3 if end >= 0 else -1
        else:
            begin = text.find(">", m.end()) + 1
            closing = re.compile(rf"</{m.group(1)}", re.IGNORECASE).search(text, begin) if begin else None
            end = closing.start() if closing else -1
        if end < 0:
            break
        out.append(text[done:begin])
        done = end
    return "".join(out) + text[done:]


def page_risk(text: str) -> tuple[str | None, str | None]:
    """(why this HTML must not be parsed, why it may only be parsed in a process of its own); both None for a normal
    page. An "e<t" in a script with much data after it looks like an absurd tag. The parser does not read it as one,
    but what is a script for this program could be something else for the parser, so such a page is not trusted: it
    is read in a child process that is stopped after MAX_SUSPICIOUS_PAGE_SECONDS."""
    problem = page_problem(text)
    if problem is None:
        return None, None
    without = _without_raw_text(text)
    return (problem, None) if without == text or page_problem(without) else (None, problem)


# Set in a child process: the page was looked at by page_risk() and the process has a time limit.
_IN_CHILD = False


# Characters that are not allowed in HTML. The text library drops them before it parses, so they go before the check.
_CONTROL_CHARACTERS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]")


def _page_to_parse(body: bytes) -> tuple[bytes, bool, str | None]:
    """(the page as UTF-8 exactly as the text library will parse it, whether it was cut, why it needs a process of
    its own). Raises PageRefused.

    The library unpacks and decodes what it is given by itself, so that is done here first, with its own function:
    otherwise a compressed or UTF-16 page would pass the check unseen. The result is bytes, never str: htmldate
    takes a str that looks like an address for a page to download."""
    from trafilatura.utils import decode_file

    text = _CONTROL_CHARACTERS.sub("", decode_file(_first_part(body, MAX_PARSE_HTML_BYTES)))
    page = text.encode("utf-8", errors="replace")
    data = _first_part(page, MAX_PARSE_HTML_BYTES)
    cut = len(body) > MAX_PARSE_HTML_BYTES or len(data) < len(page)
    text = data.decode("utf-8", errors="replace")
    if decode_file(data) != text:
        raise PageRefused("compressed data inside compressed data")
    problem, suspicious = page_risk(text)
    if problem:
        raise PageRefused(problem)
    return data, cut, suspicious


def parse_html(body: bytes, url: str, today: date) -> Outcome:
    """The text, publisher, date and title of a page. Raises PageRefused for a page that is not safe to parse here."""
    data, cut, suspicious = _page_to_parse(body)
    if suspicious:
        raise PageRefused(suspicious)
    return _parse_checked_html(data, url, today, cut)


def _parse_checked_html(body: bytes, url: str, today: date, cut: bool) -> Outcome:
    import trafilatura
    from htmldate import find_date

    max_date = today.isoformat()  # never accept a date in the future
    doc = trafilatura.bare_extraction(
        body, url=url, with_metadata=True, include_comments=False, include_tables=True,
        date_extraction_params={"extensive_search": False, "original_date": True,
                                "max_date": max_date},
    )
    text = _clean(doc.text or "") if doc else ""
    published = _to_date(doc.date) if doc else None
    source = "page metadata" if published else None
    if published is None:
        try:
            published = _to_date(find_date(body, extensive_search=True, original_date=True,
                                           url=url, max_date=max_date))
        except Exception:  # noqa: BLE001 - a date we cannot find is "unknown", not a failure
            published = None
        source = "htmldate extensive search" if published else None
    return Outcome(EXTRACT_OK, text=text, published_at=published, date_source=source,
                   reason=f"only the first {MAX_PARSE_HTML_BYTES / 1048576:g} MB of the page were read" if cut else "",
                   publisher=(doc.sitename if doc and doc.sitename else None) or _host(url),
                   title=(doc.title if doc else None) or None, final_url=url, content_type="html")


def _html_child(conn, body: bytes, url: str, today: date, cut: bool, max_memory_bytes: int = 0) -> None:
    """Runs in a child process: the text library needs minutes for some pages with many small elements."""
    try:
        _apply_memory_limit(max_memory_bytes)
        conn.send(("ok", _parse_checked_html(body, url, today, cut)))
    except MemoryError:
        conn.send(("memory", ""))
    except Exception as exc:  # noqa: BLE001 - reported back to the parent as a failure reason
        conn.send(("error", f"{type(exc).__name__}: {exc}"))
    finally:
        conn.close()


def parse_html_limited(body: bytes, url: str, today: date, settings: ExtractSettings) -> Outcome:
    """parse_html with a time limit. A normal page is read here; a large or suspicious one (page_risk) in a separate
    process that is stopped after MAX_PARSE_HTML_SECONDS or MAX_SUSPICIOUS_PAGE_SECONDS. Raises PageRefused."""
    data, cut, suspicious = _page_to_parse(body)
    if not suspicious and len(data) <= _LARGE_PAGE_CHARS and data.count(b"<") <= _LARGE_PAGE_TAGS:
        return _parse_checked_html(data, url, today, cut)
    return _in_child(_html_child, (data, url, today, cut), settings,
                     MAX_SUSPICIOUS_PAGE_SECONDS if suspicious else MAX_PARSE_HTML_SECONDS)


def _in_child(job, args: tuple, settings: ExtractSettings, seconds: float):
    """What job() sends back from a child process with the memory limit of the settings. Raises PageRefused."""
    kind, value = _run_child(job, (*args, int(settings.pdf_max_memory_mb * 1024 * 1024)), seconds)
    if kind == "ok":
        return value
    raise PageRefused({"timeout": f"reading it took longer than {seconds:g}s, stopped",
                       "memory": "reading it needs too much memory",
                       "died": f"the reader stopped unexpectedly (exit code {value}), possibly out of memory",
                       }.get(kind, value))


def _run_child(job, args: tuple, seconds: float) -> tuple[str, object]:
    """job(connection, *args) in a child process that is stopped after `seconds`. Returns what it sent, as
    (kind, value), or ("timeout", None) or ("died", exit code)."""
    ctx = multiprocessing.get_context("spawn")
    receiver, sender = ctx.Pipe(duplex=False)
    proc = ctx.Process(target=job, daemon=True, args=(sender, *args))
    proc.start()
    sender.close()
    try:
        if not receiver.poll(seconds):
            return "timeout", None
        return receiver.recv()
    except (EOFError, OSError):
        proc.join(5)
        return "died", proc.exitcode
    finally:
        receiver.close()
        if proc.is_alive():
            proc.kill()
        proc.join(5)


# pypdf 7 Configuration fields that cap how large one stream may grow when decoded.
_PYPDF_OUTPUT_LIMITS = (
    "zlib_maximum_output_length", "lzw_maximum_output_length", "jbig2_maximum_output_length",
    "run_length_maximum_output_length", "brotli_maximum_output_length",
    "array_based_stream_maximum_output_length", "maximum_declared_stream_length",
    "image_maximum_buffer_size",
)


class PdfLimitError(ValueError):
    """The PDF is over a safety limit in config/extract.toml."""


def parse_pdf(body: bytes, url: str, *, max_pages: int | None = None,
              max_stream_bytes: int | None = None) -> Outcome:
    """Parse a PDF in memory. Raises on a broken PDF or one over the limits.

    The decode limits are set for the current execution context only; call this
    through parse_pdf_isolated so they apply to the child process.
    """
    import pypdf
    from pypdf import PdfReader

    if max_stream_bytes:
        # pypdf raises LimitReachedError instead of decompressing beyond this size.
        pypdf.overwrite_configuration(**{name: max_stream_bytes for name in _PYPDF_OUTPUT_LIMITS})
    reader = PdfReader(io.BytesIO(body))
    if reader.is_encrypted and not reader.decrypt(""):
        raise ValueError("PDF is password-protected")
    pages = len(reader.pages)
    if max_pages and pages > max_pages:
        raise PdfLimitError(f"PDF has {pages} pages (limit {max_pages}), not parsed")
    parts, decoded_total = [], 0
    for page in reader.pages:
        # extract_text() swallows decode-limit errors and returns "", so decode the
        # content stream first: a decompression bomb then fails with a clear reason.
        contents = page.get_contents()
        if contents is not None:
            decoded_total += len(contents.get_data())
            # The same limit also applies to the whole document, so many pages that
            # are each under the limit cannot add up to an unbounded amount.
            if max_stream_bytes and decoded_total > max_stream_bytes:
                raise PdfLimitError(f"PDF content expands to more than "
                                    f"{max_stream_bytes // (1024 * 1024)} MB in total, not parsed")
        parts.append(page.extract_text() or "")
    text = _clean("\n\n".join(parts))
    meta = reader.metadata
    try:
        published = _to_date(meta.creation_date) if meta else None
    except Exception:  # noqa: BLE001 - malformed metadata date: leave it unknown
        published = None
    title = meta.title.strip() if meta and meta.title else None
    return Outcome(EXTRACT_OK, text=text, published_at=published,
                   date_source="PDF creation date" if published else None,
                   publisher=_host(url), title=title or None, final_url=url, content_type="pdf", pages=pages)


def _apply_memory_limit(max_bytes: int) -> None:
    """Cap the address space of this (child) process. Linux/POSIX only; Windows has no setrlimit.

    The limit never goes above the current hard limit (setrlimit raises ValueError then). If the
    limit cannot be set at all, the PDF is parsed without it: the parse timeout still protects us.
    """
    if not max_bytes or os.name != "posix":
        return
    try:
        import resource
        _soft, hard = resource.getrlimit(resource.RLIMIT_AS)
        limit = max_bytes if hard == resource.RLIM_INFINITY else min(max_bytes, hard)
        resource.setrlimit(resource.RLIMIT_AS, (limit, limit))
    except (ValueError, OSError):
        pass


def _pdf_worker(conn, body: bytes, url: str, max_pages: int, max_stream_bytes: int,
                max_memory_bytes: int = 0) -> None:
    """Runs in a child process so a hostile PDF cannot hang or exhaust the main program."""
    try:
        _apply_memory_limit(max_memory_bytes)
        conn.send(("ok", parse_pdf(body, url, max_pages=max_pages, max_stream_bytes=max_stream_bytes)))
    except MemoryError:
        conn.send(("memory", ""))
    except Exception as exc:  # noqa: BLE001 - reported back to the parent as a failure reason
        conn.send(("error", f"{type(exc).__name__}: {exc}"))
    finally:
        conn.close()


def parse_pdf_isolated(body: bytes, url: str, settings: ExtractSettings) -> Outcome:
    """parse_pdf in a separate process with a time limit. Never raises."""
    max_stream = int(settings.pdf_max_decompressed_mb * 1024 * 1024)
    max_memory = int(settings.pdf_max_memory_mb * 1024 * 1024)
    kind, value = _run_child(_pdf_worker, (body, url, settings.max_pdf_pages, max_stream, max_memory),
                             settings.pdf_parse_timeout_seconds)
    if kind == "ok":
        return value
    reason = {
        "timeout": f"PDF parsing took longer than {settings.pdf_parse_timeout_seconds:g}s, stopped",
        "died": f"PDF parser stopped unexpectedly (exit code {value}); possibly out of memory",
        "memory": f"PDF 超過記憶體上限（{settings.pdf_max_memory_mb:g} MB）",
    }.get(kind, f"PDF: {value}")
    return Outcome(EXTRACT_FAILED, reason, final_url=url, content_type="pdf")


# ---------- links to the full report, and forms (full report B) ----------

MAX_REPORT_LINKS = 5
MAX_LINK_TEXT_CHARS = 120
MAX_FORM_FIELDS = 20
MAX_FORM_CTA = 5
# Limits on the work done for one page. The page is someone else's and may be built to be slow to read: only its
# first part is parsed, and only so many elements and so much text are looked at. A real report page is far below
# all three (its download links and its form are not megabytes into the HTML).
MAX_SCAN_HTML_BYTES = 2 * 1024 * 1024
MAX_SCAN_ELEMENTS = 20000
MAX_SCAN_TEXT_CHARS = 2_000_000
MAX_SCORED_LINKS = 2000             # candidates of one page that are compared with the title
MAX_FORM_VISITS = 300_000           # elements passed while the fields of all forms are looked for
_CHARSET = re.compile(rb"charset\s*=\s*[\"']?\s*([A-Za-z0-9_.:-]{2,40})", re.IGNORECASE)
_NOT_FILLED_IN = ("hidden", "submit", "button", "image", "reset")      # input types a person does not fill in


def _decode_html(body: bytes) -> str:
    """The page as text: UTF-8 if it is valid UTF-8, else the charset the page names, else UTF-8 with the
    undecodable bytes replaced. Never raises."""
    try:
        return body.decode("utf-8")
    except UnicodeDecodeError:
        pass
    named = _CHARSET.search(body[:4096])
    if named:
        try:
            return body.decode(named.group(1).decode("ascii"))
        except (LookupError, ValueError):       # unknown or unusable charset name, or bytes it cannot decode
            pass
    return body.decode("utf-8", errors="replace")


def _text_to_parse(body: bytes) -> str:
    """The first part of a page as _html_tree gives it to the parser."""
    return _decode_html(_scan_part(body)).replace("\x00", "").replace("\x0c", " ")


def _html_tree(body: bytes):
    """The parsed page, or None when there is nothing to parse. Comments are dropped; broken markup is repaired
    by the parser. Raises PageRefused and what lxml raises (the two callers catch everything)."""
    from lxml import etree

    text = _text_to_parse(body)
    if not text.strip():
        return None
    problem = None if _IN_CHILD else page_problem(text)
    if problem:
        raise PageRefused(problem)
    parser = etree.HTMLParser(recover=True, remove_comments=True, remove_pis=True, no_network=True,
                              encoding="utf-8")
    return etree.fromstring(text.encode("utf-8", errors="replace"), parser)


def _scan_part(body: bytes) -> bytes:
    """The first MAX_SCAN_HTML_BYTES of a page (all of a normal page)."""
    return _first_part(body, MAX_SCAN_HTML_BYTES)


def _first_part(body: bytes, limit: int) -> bytes:
    """At most the first `limit` bytes. The cut never ends inside a UTF-8 character, so a long UTF-8 page still
    decodes as UTF-8."""
    if len(body) <= limit:
        return body
    cut = body[:limit]
    for back in (1, 2, 3):                  # a character cut in two has its first byte among the last three
        byte = cut[-back]
        if byte >= 0xC0:                    # first byte of a character of 2, 3 or 4 bytes
            needs = 2 if byte < 0xE0 else 3 if byte < 0xF0 else 4
            return cut[:-back] if needs > back else cut
        if byte < 0x80:                     # ASCII: nothing was cut
            return cut
    return cut


class _TextBudget:
    """Counts the visible text read and the elements visited during one scan. Elements can be nested, so the texts
    of many elements can add up to far more than the page itself: once MAX_SCAN_TEXT_CHARS were read (an element
    without text counts as one) the scan stops, also in the middle of an element (`spent`)."""

    def __init__(self) -> None:
        self.read = 0

    @property
    def spent(self) -> bool:
        return self.read >= MAX_SCAN_TEXT_CHARS

    def text_of(self, element) -> str:
        """The text of an element as one line (scripts and styles inside it left out)."""
        from lxml import etree

        parts: list[str] = []
        walker = etree.iterwalk(element, events=("start", "end"))
        for event, node in walker:
            if event == "start" and node.tag in ("script", "style"):
                walker.skip_subtree()
                continue
            part = node.text if event == "start" else node.tail if node is not element else None
            self.read += 1 + len(part or "")
            if part:
                parts.append(part)
            if self.spent:
                break
        return _one_line("".join(parts))


def _one_line(text: str | None) -> str:
    return " ".join((text or "").split())


@lru_cache(maxsize=8)
def _word_pattern(words: tuple[str, ...]) -> re.Pattern | None:
    """One of `words` at the beginning of a word ("ebook" is in "Our ebooks", not in "Facebook"). Chinese words have
    no spaces around them: they count anywhere."""
    parts = [(r"(?<![a-z0-9])" if word[0].isascii() else "") + re.escape(word) for word in words if word]
    return re.compile("|".join(parts)) if parts else None


def _has_word(text: str, words: tuple[str, ...]) -> bool:
    pattern = _word_pattern(words)
    return pattern is not None and pattern.search(text.lower()) is not None


def offers_another_document(text: str, url: str | None, title: str | None, settings: FullReportSettings) -> bool:
    """A link or button to a sample, a brochure, the terms: its text or the path of its URL says so, and the title
    of the report does not have the word. A file that is named like the report is not refused for its link text
    ("The report. See also our privacy policy")."""
    if url and names_another_document(url_words(url), title, settings):
        return True
    return names_another_document(text, title, settings) and not (url and file_names_report(url, title, settings))


def _own_page(base_url: str) -> str:
    try:
        return urldefrag(base_url)[0]
    except ValueError:
        return base_url


def has_credentials(url: str) -> bool:
    """A URL with a user name or password in it (https://user:password@host/). Such a link is never followed."""
    return "@" in urlsplit(url).netloc


def _link_target(href: str | None, base_url: str) -> str | None:
    """An absolute http(s) URL without its fragment, or None for a link that cannot be followed (empty, another
    scheme, no host, a user name or password in it, unparsable) or that only points back at the page itself."""
    href = (href or "").strip()
    if not href:
        return None
    try:
        url = urldefrag(urljoin(base_url, href))[0]
        parts = urlsplit(url)
        host = parts.hostname
    except ValueError:
        return None
    if (parts.scheme not in ("http", "https") or not host or has_credentials(url)
            or any(c.isspace() for c in parts.netloc)):
        return None
    return None if url == _own_page(base_url) else url


def _is_pdf_path(url: str) -> bool:
    return urlsplit(url).path.lower().endswith(".pdf")


_MENU, _EDGE, _CONTENT = {"nav", "navigation"}, {"header", "footer", "banner", "contentinfo"}, {"main", "article"}


def _content_links(tree):
    """The <a> elements of the page's content, in document order. The menus, the header and the footer are the frame
    every page of the site has: its files are not this page's report. The nearest element decides, because broken
    HTML often has the whole content inside a <header> that was never closed. A <header> or <footer> inside <main>
    or <article> belongs to the content; a menu never does."""
    from lxml import etree

    in_frame, in_content, opened = False, False, []     # opened: (element, what held outside of it)
    for event, element in etree.iterwalk(tree, events=("start", "end")):
        if event == "end":
            if opened and opened[-1][0] is element:
                _, in_frame, in_content = opened.pop()
            continue
        kinds = {element.tag, *(element.get("role") or "").lower().split()}
        if kinds & _CONTENT or kinds & _MENU or (kinds & _EDGE and not in_content):
            opened.append((element, in_frame, in_content))
            in_frame = not kinds & _CONTENT
            in_content = in_content or not in_frame
        if element.tag == "a" and not in_frame:
            yield element


def find_report_links(body: bytes, base_url: str, settings: FullReportSettings, title: str | None = None) -> list[dict]:
    """Links on an HTML page that may lead to the full report, at most MAX_REPORT_LINKS:
    [{"url", "text", "kind"}]. kind "pdf": the URL path ends in .pdf. kind "page": the link's text, title or
    aria-label has one of settings.link_words. The links that name the report best come first (link_scorer: words of
    `title` in the text and the URL); among equals, and without a title, PDF links first, then pages, each in document
    order. The same URL once. Left out: links in the header, the menus and the footer of the page (_content_links), links to
    settings.ignored_link_hosts, and links to a sample, a brochure or the like (offers_another_document; `title` is
    the report's title, which may have such a word itself).
    Only reads the bytes it is given: no network. Never raises (bad HTML gives fewer links or none).
    The work is bounded whatever the page holds: only the first MAX_SCAN_HTML_BYTES are read, at most
    MAX_SCAN_ELEMENTS links are looked at, and the scan stops once nothing more can be added (with a title a later
    link can always be the better one)."""
    try:
        tree = _html_tree(body)
        anchors = iter(()) if tree is None else islice(_content_links(tree), MAX_SCAN_ELEMENTS)
    except Exception:  # noqa: BLE001 - a page that cannot be parsed has no links
        return []
    pdfs, pages, seen = [], [], set()
    budget = _TextBudget()
    score = link_scorer(title, settings, _host(base_url))
    # with a title a later link can be the better one; without one nothing can be added after five PDFs
    most = MAX_SCORED_LINKS if score else None
    while (len(pdfs) + len(pages) < most if score else len(pdfs) < MAX_REPORT_LINKS) and not budget.spent:
        try:
            a = next(anchors, None)
        except Exception:  # noqa: BLE001 - a tree that cannot be walked further has no more links
            break
        if a is None:
            break
        try:
            url = _link_target(a.get("href"), base_url)
            if url is None or url in seen or domain_matches(_host(url), settings.ignored_link_hosts):
                continue
            if _is_pdf_path(url):
                kind, bucket = "pdf", pdfs
            elif score is None and len(pages) >= MAX_REPORT_LINKS:
                continue                      # a sixth page link is never returned: not worth reading its text
            else:
                kind, bucket = "page", pages
            text = budget.text_of(a)
            if kind == "page" and not _has_word(
                    " ".join((text, a.get("title") or "", a.get("aria-label") or "")), settings.link_words):
                continue
            if offers_another_document(text, url, title, settings):
                continue
            seen.add(url)
            bucket.append({"url": url, "text": text[:MAX_LINK_TEXT_CHARS], "kind": kind})
        except Exception:  # noqa: BLE001 - one odd link never costs the others
            continue
    found = pdfs + pages
    if score is not None:           # at most MAX_SCORED_LINKS
        found.sort(key=lambda x: -score(x["text"], x["url"]))       # stable: equals stay in the order above
    return found[:MAX_REPORT_LINKS]


def _is_search_form(form, inputs: list) -> bool:
    described = " ".join((form.get(name) or "") for name in ("role", "class", "id", "action", "name")).lower()
    return "search" in described or any((i.get("type") or "").lower() == "search" for i in inputs)


def _is_email_input(element) -> bool:
    return ((element.get("type") or "").lower() == "email"
            or "email" in (element.get("name") or "").lower() or "email" in (element.get("id") or "").lower())


def _field_name(element) -> str:
    for attribute in ("name", "id", "aria-label", "placeholder"):
        value = _one_line(element.get(attribute))
        if value:
            return value[:MAX_LINK_TEXT_CHARS]
    return ""


def _has_usable_href(element) -> bool:
    href = (element.get("href") or "").strip().lower()
    return bool(href) and not href.startswith(("#", "javascript:"))


def has_form_script(body: bytes, settings: FullReportSettings) -> bool:
    """The page loads a form of one of the form services (settings.form_signals); a marker that is also there when
    the service only counts visitors (settings.tracker_markers) is not enough."""
    low = _decode_html(_scan_part(body)).lower()
    return any(m and m in low for markers in settings.form_signals.values() for m in markers
               if m not in settings.tracker_markers)


def detect_form(body: bytes, settings: FullReportSettings, title: str | None = None) -> dict | None:
    """What on an HTML page looks like "leave your details to get the report":
    {"signals": [...], "fields": [...], "cta": [...]}, or None when all three are empty.
    signals: the form services (settings.form_signals) whose marker is in the HTML, plus "form" for a <form>
    with an email input that is not a search form. fields: the inputs a person fills in on such a form.
    cta: texts of buttons, and of links that go nowhere or to a place on the same page (#form), that have one of
    settings.link_words; not the ones that offer a sample or a brochure (`title`: as in find_report_links).
    Only reads the bytes it is given: nothing is filled in, nothing is sent. Never raises."""
    try:
        return _detect_form(body, settings, title)
    except Exception:  # noqa: BLE001 - a page that cannot be parsed shows no form
        return None


def _links_child(conn, body: bytes, url: str, settings: FullReportSettings, title: str | None,
                 max_memory_bytes: int = 0) -> None:
    """Runs in a child process: the links and the form of a page that is not trusted (page_risk)."""
    global _IN_CHILD
    _IN_CHILD = True
    try:
        _apply_memory_limit(max_memory_bytes)
        conn.send(("ok", (find_report_links(body, url, settings, title=title), detect_form(body, settings, title=title))))
    except MemoryError:
        conn.send(("memory", ""))
    except Exception as exc:  # noqa: BLE001 - reported back to the parent as a failure reason
        conn.send(("error", f"{type(exc).__name__}: {exc}"))
    finally:
        conn.close()


def read_links_and_form(body: bytes, url: str, settings: FullReportSettings, limits: ExtractSettings,
                        title: str | None = None) -> tuple[list[dict], dict | None]:
    """find_report_links and detect_form of one page: here for a normal page, in a child process with a time limit for
    one that only might be absurd (page_risk). Raises PageRefused for a page that is not read at all."""
    problem, suspicious = page_risk(_text_to_parse(body))
    if problem:
        raise PageRefused(problem)
    if suspicious:
        return _in_child(_links_child, (body, url, settings, title), limits, MAX_SUSPICIOUS_PAGE_SECONDS)
    return find_report_links(body, url, settings, title=title), detect_form(body, settings, title=title)


def _visited(root, tags: tuple[str, ...], visits):
    """The elements of root with one of these tags. Every element passed on the way uses up one of `visits`, also
    when it is passed again for another form around it."""
    for element, _ in zip(root.iter(), visits):
        if element.tag in tags:
            yield element


def _detect_form(body: bytes, settings: FullReportSettings, title: str | None) -> dict | None:
    body = _scan_part(body)
    low = _decode_html(body).lower()
    signals = [name for name, markers in settings.form_signals.items() if any(m and m in low for m in markers)]
    fields: list[str] = []
    cta: list[str] = []
    tree = _html_tree(body)
    if tree is not None:
        # every loop below stops at its cap and looks at MAX_SCAN_ELEMENTS elements at most (all loops together)
        looked_at = 0
        visits = iter(range(MAX_FORM_VISITS))
        seen_fields: set[str] = set()
        for form in tree.iter("form"):
            looked_at += 1
            if looked_at > MAX_SCAN_ELEMENTS or (len(fields) >= MAX_FORM_FIELDS and "form" in signals):
                break
            inputs = list(islice(_visited(form, ("input", "select", "textarea"), visits),
                                 MAX_SCAN_ELEMENTS - looked_at + 1))
            looked_at += len(inputs)
            if _is_search_form(form, inputs) or not any(_is_email_input(i) for i in inputs):
                continue
            if "form" not in signals:
                signals.append("form")
            for element in inputs:
                if len(fields) >= MAX_FORM_FIELDS:
                    break
                if element.tag == "input" and (element.get("type") or "text").lower() in _NOT_FILLED_IN:
                    continue
                name = _field_name(element)
                if name and name not in seen_fields:
                    seen_fields.add(name)
                    fields.append(name)
        budget = _TextBudget()
        seen_cta: set[str] = set()
        for element in islice(tree.iter("button", "a"), max(0, MAX_SCAN_ELEMENTS - looked_at)):
            if len(cta) >= MAX_FORM_CTA or budget.spent:
                break
            if element.tag == "a" and _has_usable_href(element):
                continue                      # a real link is a candidate (find_report_links), not a button
            text = budget.text_of(element)[:MAX_LINK_TEXT_CHARS]
            if (text and text not in seen_cta and _has_word(text, settings.link_words)
                    and not offers_another_document(text, None, title, settings)):
                seen_cta.add(text)
                cta.append(text)
    if not (signals or fields or cta):
        return None
    return {"signals": signals, "fields": fields[:MAX_FORM_FIELDS], "cta": cta[:MAX_FORM_CTA]}


def _kind(content_type: str, body: bytes) -> str | None:
    ct = content_type.lower()
    if "pdf" in ct or body[:5] == b"%PDF-":
        return "pdf"
    if "html" in ct or "xml" in ct:
        return "html"
    if ct.startswith("text/plain"):
        return "text"
    if not ct and body.lstrip()[:15].lower().startswith((b"<!doctype html", b"<html")):
        return "html"
    return None


def extract_url(url: str, fetcher: PoliteFetcher, today: date,
                fullreport: FullReportSettings | None = None) -> Outcome:
    """Fetch and parse one URL. Never raises: every problem becomes an Outcome.

    With `fullreport` settings the outcome of a page that was read also carries the links that may lead to the
    full report and the form on the page (report_links, form); a PDF lists itself."""
    try:
        early, body, final_url, content_type = fetcher.fetch(url)
        if early:
            return early
        kind = _kind(content_type, body)
        if kind == "pdf":
            outcome = parse_pdf_isolated(body, final_url, fetcher.settings)
            if outcome.status != EXTRACT_OK:
                return outcome
            if fullreport is not None:
                outcome.report_links = [{"url": stored_url(url, final_url), "text": "", "kind": "pdf"}]
        elif kind == "html":
            outcome = parse_html_limited(body, final_url, today, fetcher.settings)
            if fullreport is not None:
                try:
                    outcome.report_links, outcome.form = read_links_and_form(
                        body, final_url, fullreport, fetcher.settings, title=outcome.title)
                except PageRefused as exc:      # the text is there: only the links stay unknown, and the row says so
                    outcome.reason = outcome.reason or f"links not read: {exc.problem}"
        elif kind == "text":
            outcome = Outcome(EXTRACT_OK, text=_clean(body.decode("utf-8", errors="replace")),
                              publisher=_host(final_url), final_url=final_url, content_type="text")
        else:
            return Outcome(EXTRACT_FAILED, f"unsupported content type: {content_type or 'unknown'}",
                           final_url=final_url)
    except UnsafeAddress as exc:
        return Outcome(EXTRACT_BLOCKED, f"internal address: {exc}")
    except CredentialsInUrl as exc:
        return Outcome(EXTRACT_BLOCKED, str(exc))
    except FetchRefused as exc:
        return Outcome(EXTRACT_FAILED, str(exc))
    except httpx.TimeoutException as exc:
        return Outcome(EXTRACT_FAILED, f"timeout after {timeout_seconds_of(exc, fetcher.settings):g}s")
    except httpx.HTTPError as exc:
        return Outcome(EXTRACT_FAILED, f"network error: {type(exc).__name__}: {exc}")
    except Exception as exc:  # noqa: BLE001 - parse errors are recorded, not raised
        return Outcome(EXTRACT_FAILED, f"{type(exc).__name__}: {exc}")

    chars = len(outcome.text or "")
    if chars < fetcher.settings.min_text_chars:
        return Outcome(EXTRACT_FAILED,
                       f"only {chars} characters extracted from {outcome.content_type} "
                       f"(< {fetcher.settings.min_text_chars}); page may need JavaScript or be empty",
                       publisher=outcome.publisher, published_at=outcome.published_at,
                       date_source=outcome.date_source, final_url=outcome.final_url,
                       content_type=outcome.content_type, report_links=outcome.report_links,
                       form=outcome.form)
    return outcome


# ---------- run ----------

@dataclass
class ExtractSummary:
    run_id: str
    counts: Counter = field(default_factory=Counter)
    report_ids: list[int] = field(default_factory=list)

    @property
    def total(self) -> int:
        return sum(self.counts.values())


def select_reports(session: Session, ids: list[int] | None = None, retry_failed: bool = False,
                   limit: int | None = None, max_retries: int = 3) -> list[Report]:
    """Reports with status "new" not extracted yet.

    With retry_failed, also failed ones that are worth another try: the reason is
    retryable, fewer than max_retries retries were made, and no permanent failure.
    """
    pending = Report.extract_status.is_(None)
    if retry_failed:
        pending = or_(pending, and_(
            Report.extract_status == EXTRACT_FAILED,
            func.coalesce(Report.extract_retries, 0) < max_retries,
            func.coalesce(Report.extract_gave_up, False).is_(False)))
    stmt = select(Report).where(Report.status == "new", pending).order_by(Report.id)
    if ids:
        stmt = stmt.where(Report.id.in_(ids))
    picked = [r for r in session.scalars(stmt)
              if r.extract_status != EXTRACT_FAILED or is_retryable(r.extract_error)]
    return picked[:limit] if limit else picked


def _save(engine, report_id: int, outcome: Outcome, *, retry: bool = False,
          max_retries: int = 3) -> tuple[date | None, str]:
    """Store one result. Returns (publish date, final failure reason incl. give-up note)."""
    with Session(engine) as session, session.begin():
        r = session.get(Report, report_id)
        reason = outcome.reason or ""
        if retry:
            r.extract_retries = (r.extract_retries or 0) + 1
            if outcome.status == EXTRACT_FAILED and r.extract_retries >= max_retries:
                r.extract_gave_up = True
                reason += GAVE_UP_NOTE.format(n=r.extract_retries)
        r.extract_status = outcome.status
        r.extract_error = None if outcome.status == EXTRACT_OK else (reason or None)
        r.extracted_at = datetime.now(UTC)
        r.final_url = stored_url(r.url, outcome.final_url) if outcome.final_url else None
        if outcome.status == EXTRACT_OK:
            r.extracted_text = outcome.text
        if outcome.report_links is not None:      # the page was read: what it offers replaces what was stored
            r.report_links = json.dumps(outcome.report_links, ensure_ascii=False)
            r.form_fields = json.dumps(outcome.form, ensure_ascii=False) if outcome.form else None
        if outcome.publisher:
            r.publisher = outcome.publisher
        if outcome.published_at and not r.published_at:
            r.published_at = outcome.published_at
        if outcome.title and not r.title:
            r.title = outcome.title
        return r.published_at, reason


def run_extract(*, engine=None, settings: ExtractSettings | None = None,
                fetcher: PoliteFetcher | None = None, ids: list[int] | None = None,
                retry_failed: bool = False, max_retries: int = 3, limit: int | None = None,
                today: date | None = None, run_id: str | None = None, echo=None,
                fullreport_settings: FullReportSettings | None = None) -> ExtractSummary:
    engine = init_db(engine or get_engine())
    summary = ExtractSummary(run_id=run_id or new_run_id())
    echo = echo or (lambda *_: None)
    today = today or date.today()
    try:
        settings = settings or (fetcher.settings if fetcher else load_extract_settings())
        fullreport_settings = fullreport_settings or load_fullreport_settings()
    except SettingsError as exc:
        log_activity(f"{STEP}_run", run_id=summary.run_id, error=str(exc), engine=engine)
        raise
    own_fetcher = fetcher is None
    fetcher = fetcher or PoliteFetcher(settings)

    with Session(engine) as session:
        todo = [(r.id, r.url, r.keyword_id, r.extract_status == EXTRACT_FAILED)
                for r in select_reports(session, ids, retry_failed, limit, max_retries)]

    try:
        for report_id, url, keyword_id, is_retry in todo:
            outcome = extract_url(url, fetcher, today, fullreport_settings)
            published, reason = _save(engine, report_id, outcome, retry=is_retry,
                                      max_retries=max_retries)
            summary.counts[outcome.status] += 1
            summary.report_ids.append(report_id)

            ok = outcome.status == EXTRACT_OK
            chars = len(outcome.text or "") if ok else 0
            date_note = f" ({outcome.date_source})" if outcome.date_source else ""
            detail = (f"{outcome.status} | chars={chars} | type={outcome.content_type or '-'} | "
                      f"publisher={outcome.publisher or '-'} | published={published or 'unknown'}"
                      f"{date_note} | report_id={report_id} | url={display_url(url)}")
            if outcome.final_url and outcome.final_url != url:
                detail += f" | final_url={display_url(outcome.final_url)}"
            if is_retry:
                detail += " | retry"
            if reason and outcome.status != EXTRACT_FAILED:
                detail += f" | reason: {reason}"
            log_activity(STEP, run_id=summary.run_id, keyword_id=keyword_id, source=_host(url),
                         result_count=1, kept_count=1 if ok else 0, reason=detail,
                         error=reason if outcome.status == EXTRACT_FAILED else None,
                         engine=engine)
            mark = {EXTRACT_OK: "成功", EXTRACT_RESTRICTED: "付費", EXTRACT_BLOCKED: "禁止",
                    EXTRACT_FAILED: "失敗"}[outcome.status]
            echo(f"  [{mark}] #{report_id} {_host(url)}  {f'{chars} 字' if ok else reason}")
    finally:
        if own_fetcher:
            fetcher.close()
        failed = summary.counts[EXTRACT_FAILED]
        log_activity(
            f"{STEP}_run", run_id=summary.run_id, result_count=summary.total,
            kept_count=summary.counts[EXTRACT_OK],
            reason=" ".join(f"{s}={summary.counts[s]}" for s in
                            (EXTRACT_OK, EXTRACT_RESTRICTED, EXTRACT_BLOCKED, EXTRACT_FAILED)),
            error=f"{failed} reports failed" if failed else None, engine=engine)
    return summary


def explain_unselected(engine, ids: list[int], selected: list[int], *, retry_failed: bool,
                       max_retries: int = 3) -> list[str]:
    """One line per requested id that run_extract did not pick, with the reason (nothing silent)."""
    lines = []
    with Session(engine) as session:
        for rid in ids:
            if rid in selected:
                continue
            r = session.get(Report, rid)
            if r is None:
                why = "report not found"
            elif r.status != "new":
                why = f"report status is '{r.status}', not 'new'"
            elif r.extract_status is None:
                why = "not processed (cut off by --limit)"
            elif r.extract_status != EXTRACT_FAILED:
                why = f"already extracted (extract_status '{r.extract_status}')"
            elif not retry_failed:
                why = "failed earlier; add --retry-failed to try again"
            elif r.extract_gave_up or (r.extract_retries or 0) >= max_retries:
                why = f"gave up after {r.extract_retries or 0} retries: {r.extract_error}"
            elif not is_retryable(r.extract_error):
                why = f"failure not retryable: {r.extract_error}"
            else:
                why = "not processed (cut off by --limit)"
            lines.append(f"  [略過] #{rid} {why}")
    return lines


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="Download and extract text for new reports")
    parser.add_argument("--ids", help="comma-separated report IDs")
    parser.add_argument("--limit", type=int)
    parser.add_argument("--retry-failed", action="store_true", help="also retry reports that failed before")
    args = parser.parse_args(argv)
    ids = [int(i) for i in args.ids.split(",")] if args.ids else None
    try:
        s = run_extract(ids=ids, retry_failed=args.retry_failed, limit=args.limit, echo=print)
    except SettingsError as exc:
        print(f"設定錯誤：{exc}（已寫入 activity_log）", file=sys.stderr)
        return 1
    c = s.counts
    if ids:
        for line in explain_unselected(init_db(get_engine()), ids, s.report_ids,
                                       retry_failed=args.retry_failed):
            print(line)
    print(f"\nrun_id：{s.run_id}")
    print(f"處理 {s.total} 篇：成功 {c[EXTRACT_OK]}、付費只留連結 {c[EXTRACT_RESTRICTED]}、"
          f"被禁止 {c[EXTRACT_BLOCKED]}、失敗 {c[EXTRACT_FAILED]}")
    return 1 if c[EXTRACT_FAILED] else 0


if __name__ == "__main__":
    raise SystemExit(main())
