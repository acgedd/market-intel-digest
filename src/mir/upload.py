"""s20 upload: checks for an uploaded (internal purchase) report, text extraction, background processing.

The original file is never stored: the route keeps it in memory, extract_text() reads it, and only the text is
saved. Confidential is decided by this code (file name and document properties), never by the AI, and nothing
that was in a rejected file (name, property value, text) is logged.
"""

from __future__ import annotations

import contextlib
import dataclasses
import hashlib
import io
import re
import struct
import sys
import threading
import time
import tomllib
import zipfile
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from urllib.parse import urlsplit

from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session

from mir.db import (DATE_OK, EXTRACT_OK, INTERNAL_LIBRARY, PROJECT_ROOT, REPORT_UPLOAD_PROCESSING,
                    STATUS_FILTERED_OUT, STATUS_SUMMARIZED, ActivityLog, Report, init_db, log_activity, redact)
from mir.upload_worker import CONFIDENTIAL, MIB, MSIP_NAME, IsolatedFailure, run_isolated

UPLOAD_SETTINGS_PATH = PROJECT_ROOT / "config" / "upload.toml"
NEW_FORMATS = {".docx", ".pptx", ".xlsx"}
OLD_FORMATS = {".doc": ".docx", ".ppt": ".pptx", ".xls": ".xlsx"}
MACRO_FORMATS = {".docm", ".pptm", ".xlsm"}
OFFICE_MAIN_PART = {".docx": "word/document.xml", ".pptx": "ppt/presentation.xml", ".xlsx": "xl/workbook.xml"}
OLE_MAGIC = bytes.fromhex("D0CF11E0A1B11AE1")
SHAREPOINT_HOST = "sharepoint.com"


@dataclass(frozen=True)
class UploadSettings:
    max_file_mb: float
    max_unzipped_mb: float
    form_slack_mb: float
    max_zip_entries: int
    max_license_chars: int
    max_title_chars: int
    max_publisher_chars: int
    stale_processing_hours: float
    # reading an Office file / a PDF's properties runs in a child process (upload_worker.py)
    isolated_timeout_seconds: float = 60.0
    isolated_max_memory_mb: float = 1024.0           # Linux only; Windows has no address-space limit
    max_extracted_chars: int = 5_000_000           # more text than this is rejected, never cut
    max_office_cells: int = 5_000_000              # table cells, sheet rows and cells, shapes, sections read
    max_central_dir_kb: int = 5120                 # zip central directory (the list of entries) read before opening

    @property
    def max_file_bytes(self) -> int:
        return int(self.max_file_mb * MIB)

    @property
    def max_body_bytes(self) -> int:
        """The whole request body: the file limit plus room for the form fields and multipart overhead."""
        return self.max_file_bytes + int(self.form_slack_mb * MIB)


def load_upload_settings(path: Path = UPLOAD_SETTINGS_PATH) -> UploadSettings:
    with open(path, "rb") as fh:
        data = tomllib.load(fh)
    fields = dataclasses.fields(UploadSettings)
    missing = [f.name for f in fields if f.default is dataclasses.MISSING and f.name not in data]
    if missing:
        raise ValueError(f"{Path(path).name}：缺少 {', '.join(missing)}")
    ints = {"max_zip_entries", "max_license_chars", "max_title_chars", "max_publisher_chars",
            "max_extracted_chars", "max_office_cells", "max_central_dir_kb"}
    values = {f.name: (int(data[f.name]) if f.name in ints else float(data[f.name]))
              for f in fields if f.name in data}
    return UploadSettings(**values)


class UploadError(Exception):
    """A rejected upload: HTTP status, code (API 合約) and a plain Chinese message. `log` is what the activity
    row says; it never holds the file name, a property value or any text from the file."""

    def __init__(self, status: int, code: str, detail: str, *, log: str | None = None, extra: dict | None = None,
                 params: dict | None = None):
        super().__init__(detail)
        self.status, self.code, self.detail, self.extra = status, code, detail, extra or {}
        self.params = params or None      # i18n: display values only (limits, counts); never the file name
        self.log = log or f"拒絕：{code}"


# ---------- form fields ----------

def clean_text(value: object) -> str:
    return value.strip() if isinstance(value, str) else ""


def parse_published_at(raw: str) -> date:
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", raw):
        raise UploadError(422, "invalid_field", "發布日期格式要是 YYYY-MM-DD",
                          params={"field": "published_at", "problem": "format"})
    try:
        day = date.fromisoformat(raw)
    except ValueError:
        raise UploadError(422, "invalid_field", "發布日期不是正確的日期",
                          params={"field": "published_at", "problem": "invalid"}) from None
    if day.toordinal() > datetime.now(UTC).date().toordinal() + 1:       # a day of slack for time zones
        raise UploadError(422, "future_date", "發布日期不能晚於今天")
    return day


def check_sharepoint_url(raw: str) -> str | None:
    link = raw.strip()
    if not link:
        return None
    bad = UploadError(422, "bad_sharepoint_url", "SharePoint 連結只接受 https:// 開頭、網域是 sharepoint.com 的網址")
    if len(link) > 2048 or any(ord(c) <= 32 or ord(c) == 127 or c == "\\" for c in link):
        raise bad
    try:
        parts = urlsplit(link)
        host = (parts.hostname or "").lower()
        port = parts.port
    except ValueError:
        raise bad from None
    if parts.scheme != "https" or "@" in parts.netloc or port not in (None, 443):
        raise bad
    if host != SHAREPOINT_HOST and not host.endswith("." + SHAREPOINT_HOST):
        raise bad
    return link


def file_extension(filename: str) -> str:
    name = (filename or "").replace("\\", "/").rsplit("/", 1)[-1]
    return "." + name.rsplit(".", 1)[1].lower() if "." in name else ""


def check_extension(ext: str) -> None:
    if ext in OLD_FORMATS:
        raise UploadError(415, "old_format", f"舊格式 {ext} 不收，請另存成 {OLD_FORMATS[ext]} 再上傳",
                          params={"ext": ext, "to": OLD_FORMATS[ext]})
    if ext in MACRO_FORMATS:
        raise UploadError(415, "macro", "含巨集的檔案不收，請另存成不含巨集的格式")
    if ext not in NEW_FORMATS and ext != ".pdf":
        raise UploadError(415, "unsupported_type", "只收 PDF、PowerPoint（.pptx）、Word（.docx）、Excel（.xlsx）")


# ---------- the file itself ----------

BUSY_MESSAGE = "上一份還在處理，請稍候"
_VALIDATION_LOCK = threading.Lock()


@contextlib.contextmanager
def validation_slot():
    """Only one uploaded file is opened (zip, XML, text extraction) at a time in this process: a second request
    that arrives meanwhile gets the usual 409 busy answer instead of starting more parser processes."""
    if not _VALIDATION_LOCK.acquire(blocking=False):
        raise UploadError(409, "busy", BUSY_MESSAGE)
    try:
        yield
    finally:
        _VALIDATION_LOCK.release()


def _mismatch() -> UploadError:
    return UploadError(415, "type_mismatch", "副檔名和檔案內容不符")


def _encrypted() -> UploadError:
    return UploadError(422, "encrypted", "檔案有密碼保護，請先解除密碼再上傳")


def _damaged(log: str | None = None) -> UploadError:
    return UploadError(422, "bad_structure", "檔案已損壞或結構異常，讀不出來", log=log)


def _worker_unavailable() -> UploadError:
    """The server could not start the child process that reads the file: not the file's fault."""
    return UploadError(503, "worker_unavailable", "伺服器暫時無法開啟檔案處理程序，請稍後再試",
                       log="拒絕：處理程序無法啟動（不是檔案的問題）")


def _utf16(text: str) -> bytes:
    return text.encode("utf-16-le")


def _bomb() -> UploadError:
    return UploadError(422, "bad_structure", "檔案結構異常（解壓後太大或檔案數過多），已拒絕")


class _Unreadable(Exception):
    """A zip member that cannot be read (bad data, unsupported compression). Never carries file content."""


def _check_infos(infos, settings: UploadSettings) -> None:
    """Zip headers only; nothing is decompressed. Over the limits is a zip bomb."""
    if len(infos) > settings.max_zip_entries or sum(i.file_size for i in infos) > settings.max_unzipped_mb * MIB:
        raise _bomb()


def _read_member(z: zipfile.ZipFile, name: str, limit: int = MIB) -> bytes:
    """One zip member, never more than `limit` bytes decompressed: a longer one is rejected, not truncated.
    A password-protected member is 422 encrypted; any other read error is _Unreadable."""
    try:
        if z.getinfo(name).flag_bits & 0x1:
            raise _encrypted()
        with z.open(name) as member:
            data = member.read(limit + 1)
    except UploadError:
        raise
    except Exception:  # noqa: BLE001 - zlib.error, BadZipFile, NotImplementedError, EOFError, RuntimeError ...
        raise _Unreadable from None
    if len(data) > limit:
        raise _bomb()
    return data


EOCD_SIG = b"PK\x05\x06"
EOCD64_LOCATOR_SIG = b"PK\x06\x07"
EOCD64_SIG = b"PK\x06\x06"
CENTRAL_ENTRY_SIG = b"PK\x01\x02"


def _zip64_claims(data: bytes, eocd_pos: int) -> tuple[int, int] | None:
    """(entries, size) the zip64 record behind the zip64 locator of this end record claims, else None when
    there is no locator. Both places zipfile may read the record from are looked at (right before the locator,
    and the offset the locator names; the record can be longer than 56 bytes: extensible data) and the larger
    claim counts. No record in either place (the only two places zipfile reads) gives None: zipfile then keeps the
    plain end record, whose claims are checked on their own (a real zip64 file has 0xFFFF / 0xFFFFFFFF there, which
    is over the caps)."""
    loc = eocd_pos - 20
    if loc < 0 or data[loc:loc + 4] != EOCD64_LOCATOR_SIG:
        return None
    reloff = struct.unpack_from("<Q", data, loc + 8)[0]
    entries = size = 0
    found = False
    for rec in (loc - 56, reloff):
        if 0 <= rec <= len(data) - 56 and data[rec:rec + 4] == EOCD64_SIG:
            e_disk, e_total, c_size = struct.unpack_from("<QQQ", data, rec + 24)
            entries, size = max(entries, e_disk, e_total), max(size, c_size)
            found = True
    return (entries, size) if found else None


def _central_directory_size_and_count(data: bytes) -> tuple[int, int] | None:
    """(size in bytes, number of entries) the end-of-central-directory records claim, read from the last 64 KiB
    without opening the zip (zipfile.ZipFile reads the whole directory into memory). Every end record signature
    in that window is a candidate (zipfile may take any of them, e.g. the one at the very end, when another
    signature sits inside the real record), and for each the zip64 record too; the largest claim counts.
    None: no complete record at all (ZipFile then rejects the file)."""
    base = max(len(data) - (64 * 1024 + 22), 0)
    tail = data[base:]
    size = entries = 0
    found = False
    at = tail.find(EOCD_SIG)
    while at >= 0:
        if len(tail) - at >= 22:
            found = True
            e_disk, e_total = struct.unpack_from("<2H", tail, at + 8)
            entries, size = max(entries, e_disk, e_total), max(size, struct.unpack_from("<I", tail, at + 12)[0])
            claims = _zip64_claims(data, base + at)
            if claims:
                entries, size = max(entries, claims[0]), max(size, claims[1])
        at = tail.find(EOCD_SIG, at + 1)
    return (size, entries) if found else None


def _check_central_directory(data: bytes, settings: UploadSettings) -> None:
    """Before zipfile.ZipFile is built: a central directory over the size cap, or one that says it holds more
    entries than allowed, is a zip bomb (same answer as the other zip limits). So is a file with more
    central-directory entry signatures than allowed, whatever its end record says. A record that cannot be read
    is left to ZipFile, which rejects it as a type mismatch."""
    if data.count(CENTRAL_ENTRY_SIG) > settings.max_zip_entries:
        raise _bomb()
    try:
        found = _central_directory_size_and_count(data)
    except (struct.error, ValueError):
        return
    if found is None:
        return
    size, entries = found
    if size > settings.max_central_dir_kb * 1024 or entries > settings.max_zip_entries:
        raise _bomb()


def detect_kind(data: bytes, ext: str, settings: UploadSettings | None = None) -> str:
    """"pdf", "office" or "encrypted_office". Raises 415 for a mismatch and for a macro-enabled file.
    The zip limits are checked before any member is read, and every read is bounded."""
    if ext == ".pdf":
        if b"%PDF-" not in data[:1024]:
            raise _mismatch()
        return "pdf"
    if data[:8] == OLE_MAGIC:
        if _utf16("EncryptionInfo") in data and _utf16("EncryptedPackage") in data:
            return "encrypted_office"
        raise _mismatch()
    settings = settings or load_upload_settings()
    _check_central_directory(data, settings)
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            _check_infos(z.infolist(), settings)
            names = set(z.namelist())
            if "[Content_Types].xml" not in names or OFFICE_MAIN_PART[ext] not in names:
                raise _mismatch()
            if b"macroEnabled" in _read_member(z, "[Content_Types].xml"):
                raise UploadError(415, "macro", "含巨集的檔案不收，請另存成不含巨集的格式")
    except UploadError:
        raise
    except Exception:  # noqa: BLE001 - BadZipFile, zlib.error, an unreadable member: not a real Office file
        raise _mismatch() from None
    return "office"


def check_zip_limits(data: bytes, settings: UploadSettings) -> None:
    """Headers only, nothing is unzipped. Over the limits is a zip bomb."""
    _check_central_directory(data, settings)
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            infos = z.infolist()
    except zipfile.BadZipFile:
        raise UploadError(422, "bad_structure", "檔案已損壞，讀不出來") from None
    _check_infos(infos, settings)


def _safe_xml(raw: bytes):
    from lxml import etree
    parser = etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False, huge_tree=False)
    return etree.fromstring(raw, parser)


def _local(tag: object) -> str:
    return tag.rsplit("}", 1)[-1] if isinstance(tag, str) else ""


CORE_LABELS = {"title": "標題", "subject": "主旨", "keywords": "關鍵字", "category": "類別", "description": "註解"}
BROKEN_PART_LABEL = "屬性檔（格式損壞，依原始內容判斷）"


def _core_label(root) -> str | None:
    for el in root:
        label = CORE_LABELS.get(_local(el.tag))
        if label and CONFIDENTIAL.search("".join(el.itertext())):
            return label
    return None


def _app_label(root) -> str | None:
    for el in root:
        if _local(el.tag) in ("Company", "Manager") and CONFIDENTIAL.search("".join(el.itertext())):
            return "文件屬性"
    return None


def _custom_label(root) -> str | None:
    for el in root:
        if _local(el.tag) == "property" and CONFIDENTIAL.search("".join(el.itertext())):
            return "敏感度標籤" if MSIP_NAME.match(el.get("name") or "") else "自訂屬性"
    return None


PROPERTY_PARTS = (("docProps/core.xml", _core_label), ("docProps/app.xml", _app_label),
                  ("docProps/custom.xml", _custom_label))


def _marker_in_raw(raw: bytes) -> bool:
    """For a property part whose XML does not parse: look for the Confidential markers in the raw bytes, decoded
    the ways an Office part can be written (UTF-8, UTF-16 either order, Big5)."""
    return any(CONFIDENTIAL.search(raw.decode(enc, errors="replace"))
               for enc in ("utf-8", "utf-16-le", "utf-16-be", "big5"))


def office_confidential_property(data: bytes, settings: UploadSettings | None = None) -> str | None:
    """Label of the first document property (core, app, custom) that says confidential, else None.
    Raises UploadError (zip bomb) before any part is read; a part over 1 MiB is rejected too. A part whose XML is
    broken is searched as raw text instead (never treated as "no label"); a part that cannot be read at all
    is 422 bad_structure."""
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        _check_infos(z.infolist(), settings or load_upload_settings())
        names = set(z.namelist())
        for name, scan in PROPERTY_PARTS:
            if name not in names:
                continue
            try:
                raw = _read_member(z, name)
            except _Unreadable:
                raise _damaged("拒絕：bad_structure（屬性檔讀不出來）") from None
            if not raw:
                continue
            try:
                root = _safe_xml(raw)
            except Exception:  # noqa: BLE001 - broken XML: fall back to the raw bytes
                if _marker_in_raw(raw):
                    return BROKEN_PART_LABEL
                continue
            label = scan(root)
            if label:
                return label
    return None


def pdf_confidential_property(data: bytes, settings: UploadSettings | None = None) -> str | None:
    """PDF Info properties (Title, Subject, Keywords, MSIP_Label_*_Name), read in a child process with a time
    limit. A PDF pypdf cannot read gives None here (the structure step rejects it); a child that times out or
    dies is 422 bad_structure: the file could not be checked."""
    settings = settings or load_upload_settings()
    try:
        return run_isolated("pdf_property", data, {}, timeout=settings.isolated_timeout_seconds,
                            memory_mb=settings.isolated_max_memory_mb)
    except IsolatedFailure as exc:
        if exc.kind == "spawn":
            raise _worker_unavailable() from None
        raise _damaged(f"拒絕：bad_structure（PDF 屬性檢查：{exc.kind}）") from None


def check_not_confidential(filename: str, data: bytes, kind: str, settings: UploadSettings | None = None) -> None:
    """Names and properties only. The text of the file is never read for this (see D11)."""
    if CONFIDENTIAL.search(filename or ""):
        raise UploadError(422, "confidential_filename", "檔名有標示機密（Confidential 或「機密」），已拒絕",
                          log="拒絕：標示機密")
    if kind == "encrypted_office":
        return
    try:
        label = (pdf_confidential_property(data, settings) if kind == "pdf"
                 else office_confidential_property(data, settings))
    except UploadError:
        raise
    except Exception:  # noqa: BLE001 - the zip cannot be read: the file was not checked, so it is not accepted
        raise _damaged("拒絕：bad_structure（屬性檢查讀不出來）") from None
    if label:
        raise UploadError(422, "confidential_property", f"文件屬性（{label}）標示機密，已拒絕", log="拒絕：標示機密")


class ExtractFailed(ValueError):
    """Text extraction failed. kind: password, pages, limit, timeout, memory, crash, spawn or error."""

    def __init__(self, kind: str, message: str = ""):
        super().__init__(message or kind)
        self.kind = kind


def _pdf_failure(reason: str) -> ExtractFailed:
    if "password" in reason.lower():
        return ExtractFailed("password")
    if "PdfLimitError" in reason and "pages (limit" in reason:      # parse_pdf_isolated returns the reason as text
        return ExtractFailed("pages")
    if "took longer" in reason:
        return ExtractFailed("timeout")
    if "記憶體" in reason:
        return ExtractFailed("memory")
    return ExtractFailed("error", reason)


def _extract_error(exc: ExtractFailed) -> UploadError:
    kind = exc.kind
    if kind == "password":
        return _encrypted()
    if kind == "pages":
        from mir.settings import load_extract_settings
        pages = load_extract_settings().max_pdf_pages
        return UploadError(422, "too_many_pages", f"PDF 超過 {pages} 頁，已拒絕", params={"max": pages})
    if kind == "spawn":
        return _worker_unavailable()
    if kind == "limit":
        return UploadError(422, "bad_structure", "檔案裡的文字或儲存格太多，已拒絕",
                           log="拒絕：bad_structure（超過文字或儲存格上限）")
    if kind == "timeout":
        return UploadError(422, "bad_structure", "檔案處理太久，已拒絕", log="拒絕：bad_structure（處理逾時）")
    if kind == "memory":
        return UploadError(422, "bad_structure", "檔案處理用掉太多記憶體，已拒絕",
                           log="拒絕：bad_structure（記憶體超過上限）")
    return _damaged()


def _checked(read):
    """The result of read(), or its failure as the answer the client gets."""
    try:
        return read()
    except ExtractFailed as exc:
        raise _extract_error(exc) from None
    except Exception:  # noqa: BLE001 - any other parser failure is a damaged file
        raise _damaged() from None


def check_structure_and_text(data: bytes, ext: str, kind: str, settings: UploadSettings) -> str:
    """Encryption, zip bomb, page count, enough text. Returns the extracted text."""
    if kind == "encrypted_office" or (kind == "pdf" and b"/Encrypt" in data[-4096:]):
        raise _encrypted()
    if kind == "office":
        check_zip_limits(data, settings)
    return check_enough_text(_checked(lambda: extract_text(data, ext, settings)))


def check_pdf_pages_and_text(data: bytes, settings: UploadSettings) -> tuple[int, str]:
    """check_structure_and_text for a PDF that is kept as a file (full report C): the number of pages too. Whether there
    is enough text is the caller's to ask (check_enough_text), after it made the text storable."""
    if b"/Encrypt" in data[-4096:]:
        raise _encrypted()
    return _checked(lambda: _pdf_pages_and_text(data, settings))


def check_enough_text(text: str) -> str:
    from mir.settings import load_extract_settings
    minimum = load_extract_settings().min_text_chars
    if len(text.strip()) < minimum:
        raise UploadError(422, "no_text", f"抽不到足夠的文字（少於 {minimum} 字）。目前不支援掃描檔（沒有 OCR）",
                          params={"min": minimum})
    return text


# ---------- text extraction ----------

def extract_text(data: bytes, ext: str, settings: UploadSettings | None = None) -> str:
    """Text of an uploaded file. ext is lower case with the dot. Raises ExtractFailed on a file it cannot read,
    one over the limits, or one that takes too long. Office files are read in a child process; so is a PDF."""
    settings = settings or load_upload_settings()
    if ext == ".pdf":
        return _read_pdf("pdf_text", data, settings)
    if ext in OFFICE_MAIN_PART:
        try:
            return run_isolated("office_text", data,
                                {"ext": ext, "max_chars": settings.max_extracted_chars,
                                 "max_cells": settings.max_office_cells},
                                timeout=settings.isolated_timeout_seconds, memory_mb=settings.isolated_max_memory_mb)
        except IsolatedFailure as exc:
            raise ExtractFailed(exc.kind, exc.message) from None
    raise ValueError(f"unsupported extension {ext}")


def _read_pdf(op: str, data: bytes, settings: UploadSettings) -> str:
    """Run one of the PDF operations of upload_worker.py with the limits of config/extract.toml."""
    from mir.settings import load_extract_settings
    extract_settings = load_extract_settings()
    try:
        return run_isolated(op, data,
                            {"max_pages": extract_settings.max_pdf_pages,
                             "max_stream_bytes": int(extract_settings.pdf_max_decompressed_mb * MIB),
                             "max_chars": settings.max_extracted_chars, "max_cells": 0},
                            timeout=extract_settings.pdf_parse_timeout_seconds,
                            memory_mb=extract_settings.pdf_max_memory_mb)
    except IsolatedFailure as exc:
        kind = "pages" if exc.kind == "limit" and exc.message == "pages" else exc.kind
        raise ExtractFailed(kind, exc.message) from None


def _pdf_pages_and_text(data: bytes, settings: UploadSettings) -> tuple[int, str]:
    pages, _, text = _read_pdf("pdf_pages_text", data, settings).partition("\n")
    return int(pages), text


def content_hash(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


# ---------- creating the report ----------

def _utcnow() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


def new_report(*, sha: str, text: str, title: str, publisher: str, published_at: date, license_scope: str,
               sharepoint_url: str | None) -> Report:
    now = _utcnow()
    return Report(
        url=f"upload://{sha}", content_hash=sha, title=title, publisher=publisher, published_at=published_at,
        source_type="upload", internal_only=True, library=INTERNAL_LIBRARY,
        extracted_text=text, extract_status=EXTRACT_OK, extracted_at=now, date_status=DATE_OK, status="new",
        license_scope=license_scope, sharepoint_url=sharepoint_url, upload_status="processing", uploaded_at=now,
        processing_started_at=now, created_at=now)


def processing_upload_id(session: Session) -> int | None:
    """A report whose file is being processed: an internal upload, or a PDF uploaded to an existing report (full
    report C). The server works on one uploaded file at a time, so both upload routes answer 409 busy meanwhile."""
    return session.scalar(select(Report.id).where(or_(
        and_(Report.source_type == "upload", Report.upload_status == "processing"),
        Report.report_upload_status == REPORT_UPLOAD_PROCESSING)).limit(1))


# ---------- a worker that never finished ----------

STALE_MESSAGE = "處理中斷（伺服器重開或處理程序被終止）"
_LONG_AGO = datetime(1970, 1, 1)


def reap_stale_in_session(session: Session, settings: UploadSettings, now: datetime | None = None, *,
                          legacy: bool = True) -> list[int]:
    """Mark every upload that has been `processing` for more than stale_processing_hours as failed (and 待摘要,
    so the weekly run picks it up). The clock starts at processing_started_at, else (legacy) uploaded_at.
    legacy=False looks only at rows that have processing_started_at: a row without it was written before that
    column existed, and the start-up and weekly-retry passes (legacy=True) deal with those. Returns the ids; the
    caller writes the activity rows after its transaction ends (log_activity must not wait for a lock this
    transaction holds)."""
    limit = (now or _utcnow()) - timedelta(hours=settings.stale_processing_hours)
    started = (func.coalesce(Report.processing_started_at, Report.uploaded_at, _LONG_AGO) if legacy
               else Report.processing_started_at)
    ids = []
    for r in session.scalars(select(Report).where(Report.source_type == "upload", Report.upload_status == "processing",
                                                  started < limit)):
        r.upload_status, r.upload_error, r.summary_pending = "failed", STALE_MESSAGE, True
        ids.append(r.id)
    return ids


def log_reaped(engine, ids: list[int]) -> None:
    """One red activity row per reaped upload (hard rule 8). A log failure is printed, never raised."""
    for report_id in ids:
        try:
            log_activity("upload_process", source="upload", reason=f"report_id={report_id}", error=STALE_MESSAGE,
                         engine=engine)
        except Exception as exc:  # noqa: BLE001 - log_activity already printed why
            print(f"[upload] report_id={report_id}: {STALE_MESSAGE}（動態紀錄寫不進去：{type(exc).__name__}）",
                  file=sys.stderr)


def has_stale_uploads(session: Session, settings: UploadSettings, now: datetime | None = None, *,
                      legacy: bool = True) -> bool:
    """Read-only look (no write lock): is there an upload that reap_stale_in_session would fail?"""
    limit = (now or _utcnow()) - timedelta(hours=settings.stale_processing_hours)
    started = (func.coalesce(Report.processing_started_at, Report.uploaded_at, _LONG_AGO) if legacy
               else Report.processing_started_at)
    return session.scalar(select(Report.id).where(Report.source_type == "upload", Report.upload_status == "processing",
                                                  started < limit).limit(1)) is not None


def reap_stale_uploads(engine, settings: UploadSettings, *, now: datetime | None = None, legacy: bool = True) -> int:
    """Start-up, every upload request and every weekly retry: an upload still `processing` after many hours lost
    its worker (server restarted, child killed). Without this one lost worker would block every new upload."""
    with Session(engine) as session, session.begin():
        ids = reap_stale_in_session(session, settings, now, legacy=legacy)
    log_reaped(engine, ids)
    return len(ids)


# ---------- background processing ----------

FAIL_ATTEMPTS = 5
FAIL_RETRY_SECONDS = 1.0


def _fail(engine, report_id: int, message: str, exc: BaseException | None = None) -> None:
    """Mark the upload failed. A busy database is retried a few times; if the status still cannot be written the
    problem is printed to stderr (the report stays `processing` and the reaper will fail it later).
    Never raises."""
    message = redact(message)
    saved = False
    for attempt in range(FAIL_ATTEMPTS):
        try:
            with Session(engine) as session, session.begin():
                r = session.get(Report, report_id)
                if r is not None:
                    r.upload_status, r.upload_error, r.summary_pending = "failed", message[:1000], True
            saved = True
            break
        except Exception as db_exc:  # noqa: BLE001 - usually a locked database
            last = type(db_exc).__name__
            if attempt + 1 < FAIL_ATTEMPTS:
                time.sleep(FAIL_RETRY_SECONDS)
    if not saved:
        print(f"[upload] report_id={report_id}: {message}（失敗狀態寫不進資料庫：{last}）", file=sys.stderr)
    try:
        log_activity("upload_process", source="upload", reason=f"report_id={report_id}", error=exc or message,
                     engine=engine)
    except Exception as log_exc:  # noqa: BLE001 - already failed; never raise from here
        print(f"[upload] report_id={report_id}: {message}（動態紀錄也寫不進去：{type(log_exc).__name__}）",
              file=sys.stderr)


def process_upload(report_id: int, *, engine, client=None, config=None, run_id: str | None = None) -> None:
    """Relevance, summary and quality checks for one uploaded report. Never raises: a failure keeps the report,
    marks it failed (and 待摘要, so the weekly run picks it up) and writes a red activity row.
    run_id groups the AI calls under a pipeline run (the weekly retry passes its own)."""
    try:
        from mir.filter import check_relevance
        from mir.keywords import load_pipeline_keywords
        from mir.quality import run_quality
        from mir.settings import load_summarize_settings
        from mir.summarize import summarize_reports
        engine = init_db(engine)
        config = config or load_pipeline_keywords()
        check_relevance(config, ids=[report_id], engine=engine, client=client, run_id=run_id)
        with Session(engine) as session, session.begin():
            r = session.get(Report, report_id)
            if r.relevance_level is None:
                raise RuntimeError(f"相關度判斷失敗：{r.filter_error or '沒有結果'}")
            if r.status == STATUS_FILTERED_OUT:             # an upload is kept whatever the AI thinks (D3)
                r.status, r.status_reason = "new", None
        settings = dataclasses.replace(load_summarize_settings(), relevance_levels=("高", "中", "低", "無關"))
        summarize_reports(config, settings, ids=[report_id], engine=engine, client=client, run_id=run_id)
        with Session(engine) as session:
            r = session.get(Report, report_id)
            if r.status != STATUS_SUMMARIZED:
                raise RuntimeError(f"摘要失敗：{r.summary_error or r.status_reason or r.status}")
        run_quality(config, engine=engine, only_ids=[report_id])  # an upload never changes other reports
        with Session(engine) as session, session.begin():
            r = session.get(Report, report_id)
            r.upload_status, r.upload_error, r.summary_pending = "done", None, False
    except Exception as exc:  # noqa: BLE001 - never raise (see docstring)
        try:
            _fail(engine, report_id, f"{type(exc).__name__}: {exc}", exc)
        except Exception as fail_exc:  # noqa: BLE001 - _fail does not raise; this is the last net
            print(f"[upload] report_id={report_id}: {type(exc).__name__}（{type(fail_exc).__name__}）",
                  file=sys.stderr)


STEP_RETRY = "upload_retry"


@dataclass
class RetryResult:
    found: int = 0               # uploads that were failed when the retry started
    marked_done: int = 0         # already summarized: only the upload status was fixed (no AI call)
    retried_ok: int = 0          # processed again and now done
    still_failed: int = 0        # processed again, failed again (stays 待摘要 for the next run)
    not_tried: int = 0           # left alone because the monthly AI budget or this run's cost cap ran out
    budget_stop: bool = False    # the monthly AI budget ran out
    cap_stop: bool = False       # this run's cost cap (max_cost) was reached
    internal_error: bool = False  # the retry itself broke (logged as step upload_retry); never raised
    cost_usd: float = 0.0        # AI cost of the retries (Claude calls made by this retry)

    @property
    def detail(self) -> str:
        text = (f"失敗的上傳 {self.found} 份：已有摘要改回完成 {self.marked_done}、重跑成功 {self.retried_ok}、"
                f"仍失敗 {self.still_failed}、未重跑 {self.not_tried}")
        if self.budget_stop:
            text += "；達到本月 AI 花費上限，停止重跑"
        if self.cap_stop:
            text += "；達到本次花費上限，剩下的下次繼續"
        return text


def _ai_cost_since(engine, watermark: int, run_id: str | None) -> float:
    """US$ of the Claude calls logged after activity_log row `watermark` (those of this retry; a call is a row whose
    source is the model name). With a run_id only that run's rows count."""
    query = select(func.sum(ActivityLog.cost_usd)).where(ActivityLog.id > watermark,
                                                         ActivityLog.source.like("claude-%"))
    if run_id:
        query = query.where(ActivityLog.run_id == run_id)
    with Session(engine) as session:
        return round(float(session.scalar(query) or 0.0), 8)


def retry_failed_uploads(engine, config=None, client=None, *, run_id: str | None = None,
                         echo=None, max_cost: float | None = None) -> RetryResult:
    """D10: the weekly run retries every failed upload, whatever its relevance level.

    Uploads stuck in `processing` for too long are failed first (so they are retried too). A failed upload that
    already has a summary is only marked done again. The others run process_upload once more under this run's
    run_id; their AI cost is counted in the result. It stops at once when this month's AI budget is used up or
    when the cost of the retries reaches `max_cost` (the rest stay failed and 待摘要) and says so.
    Nothing is written when there is no failed upload. Never raises."""
    from mir.budget import budget_status
    result = RetryResult()
    echo = echo or (lambda *_: None)
    try:
        engine = init_db(engine)
        reap_stale_uploads(engine, load_upload_settings())
        with Session(engine) as session:
            ids = list(session.scalars(select(Report.id).where(Report.source_type == "upload",
                                                               Report.upload_status == "failed")
                                       .order_by(Report.id)))
            watermark = session.scalar(select(func.max(ActivityLog.id))) or 0
        result.found = len(ids)
        for position, report_id in enumerate(ids):
            if budget_status(engine)["exceeded"]:
                result.budget_stop, result.not_tried = True, len(ids) - position
                break
            if max_cost is not None and result.cost_usd >= max_cost:
                result.cap_stop, result.not_tried = True, len(ids) - position
                break
            with Session(engine) as session, session.begin():
                r = session.get(Report, report_id)
                if r.status == STATUS_SUMMARIZED and r.summary:
                    r.upload_status, r.upload_error, r.summary_pending = "done", None, False
                    result.marked_done += 1
                    continue
                r.upload_status, r.processing_started_at = "processing", _utcnow()   # a new upload waits (409)
            process_upload(report_id, engine=engine, client=client, config=config, run_id=run_id)
            result.cost_usd = _ai_cost_since(engine, watermark, run_id)
            with Session(engine) as session:
                status = session.get(Report, report_id).upload_status
            if status == "done":
                result.retried_ok += 1
                continue
            result.still_failed += 1
            if budget_status(engine)["exceeded"]:
                result.budget_stop, result.not_tried = True, len(ids) - position - 1
                break
        if result.found:
            echo(f"  {result.detail}")
            stopped = ("達到本月 AI 花費上限，停止重跑" if result.budget_stop else
                       "達到本次花費上限，停止重跑" if result.cap_stop else None)
            log_activity(STEP_RETRY, run_id=run_id, source="upload", result_count=result.found,
                         kept_count=result.marked_done + result.retried_ok, reason=result.detail,
                         cost_usd=result.cost_usd or None,
                         error=stopped or (f"{result.still_failed} 份仍失敗" if result.still_failed else None),
                         engine=engine)
    except Exception as exc:  # noqa: BLE001 - logged and shown, never raised into the weekly run
        try:
            log_activity(STEP_RETRY, run_id=run_id, source="upload", reason="重試失敗的上傳時出錯", error=exc,
                         engine=engine)
        except Exception as log_exc:  # noqa: BLE001
            print(f"[upload] 重試失敗的上傳：{type(exc).__name__}（動態紀錄也寫不進去：{type(log_exc).__name__}）",
                  file=sys.stderr)
        result.still_failed = max(result.still_failed, 1)
        result.internal_error = True
    return result
