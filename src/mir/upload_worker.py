"""s20 upload: the parts that read an untrusted file, run in a child process (timeout + memory limit).

An uploaded .docx, .pptx, .xlsx or PDF is hostile input: a few KB can ask a parser for minutes of work or
gigabytes of memory (a sheet whose dimension says A1:XFD1048576, a table cell with gridSpan 3,000,000).
Reading the text of an Office file and the Confidential check of a PDF's properties therefore never run in the
API process. `run_isolated()` starts a fresh Python process (same mechanism as the PDF text parser in
extract.py), waits at most `timeout` seconds, and kills it after that. On Linux the child also gets an
address-space limit (RLIMIT_AS); Windows has no such limit, so there only the timeout protects the machine.

This module imports only the standard library at the top: the child must start fast. Nothing here logs or
returns a file name, a property value or text from the file except the extracted text itself.
"""

from __future__ import annotations

import html
import io
import json
import multiprocessing
import os
import re
import zlib
from dataclasses import dataclass

MIB = 1024 * 1024
CONFIDENTIAL = re.compile("confidential|機密", re.IGNORECASE)
MSIP_NAME = re.compile(r"^MSIP_Label_.*_Name$", re.IGNORECASE)
MAX_SHAPE_DEPTH = 40                   # nested groups in a pptx
XMP_MAX_BYTES = MIB                    # XMP metadata stream of a PDF: read at most this much, more is rejected
REPLY_KINDS = ("ok", "limit", "memory", "password", "error")
# environment variables the child never needs; removed before it parses anything (see _scrub_environment)
SECRET_NAME = re.compile(r"API_KEY|PEPPER|PASSWORD|SECRET|TOKEN|^ANTHROPIC_|^TAVILY_|^MIR_ADMIN_|^MIR_SESSION_|^MIR_AUTH_",
                         re.IGNORECASE)


class LimitExceeded(Exception):
    """The file is over one of the extraction limits (characters, cells)."""


class IsolatedFailure(Exception):
    """The child did not return a result. kind: timeout, memory, crash, limit, password or error."""

    def __init__(self, kind: str, message: str = ""):
        super().__init__(message or kind)
        self.kind, self.message = kind, message


@dataclass
class Budget:
    """Counts what has been read so far; going over a limit stops the extraction (never truncates)."""
    max_chars: int
    max_cells: int
    chars: int = 0
    cells: int = 0

    def cell(self, n: int = 1) -> None:
        self.cells += n
        if self.cells > self.max_cells:
            raise LimitExceeded("cells")

    def text(self, value: str) -> str:
        self.chars += len(value)
        if self.chars > self.max_chars:
            raise LimitExceeded("chars")
        return value


def _local(tag: object) -> str:
    return tag.rsplit("}", 1)[-1] if isinstance(tag, str) else ""


# ---------- text of the three Office formats ----------

def docx_text(data: bytes, budget: Budget) -> str:
    import docx
    from docx.text.paragraph import Paragraph
    document = docx.Document(io.BytesIO(data))
    lines: list[str] = []
    body = document.element.body
    budget.cell(len(body))                    # every body paragraph and table, empty ones too: 10 MB of <w:p/> stops here
    for child in body.iterchildren():
        name = _local(child.tag)
        if name == "p":
            lines.append(budget.text(Paragraph(child, document).text))
        elif name == "tbl":
            for tr in child.tr_lst:
                budget.cell()
                cells: list[str] = []
                seen: set[str] = set()
                # tc_lst is the cells as written in the file: row.cells would repeat a cell once for every
                # grid column it spans (gridSpan can say millions)
                for tc in tr.tc_lst:
                    budget.cell(1 + len(tc))              # the cell and every paragraph in it, empty ones too
                    text = budget.text("\n".join(Paragraph(p, None).text for p in tc.p_lst))
                    if text not in seen:                        # merged cells repeat
                        seen.add(text)
                        cells.append(text)
                lines.append(" | ".join(cells))
    seen_parts: set[str] = set()
    for section in document.sections:
        budget.cell()
        for part in (section.header, section.footer):
            budget.cell(len(part._element))
            text = budget.text("\n".join(p.text for p in part.paragraphs if p.text.strip()))
            if text and text not in seen_parts:
                seen_parts.add(text)
                lines.append(text)
    return "\n".join(line for line in lines if line.strip())


def _count_paragraphs(text_frame, budget: Budget) -> None:
    """The children of a text body (paragraphs, empty ones too) count against the cell limit before they are read."""
    budget.cell(len(text_frame._txBody))


def pptx_text(data: bytes, budget: Budget) -> str:
    from pptx import Presentation
    prs = Presentation(io.BytesIO(data))
    lines: list[str] = []

    def walk(shapes, depth: int) -> None:
        if depth > MAX_SHAPE_DEPTH:
            raise LimitExceeded("depth")
        for shape in shapes:
            budget.cell()
            if getattr(shape, "has_text_frame", False):
                _count_paragraphs(shape.text_frame, budget)           # empty paragraphs count too
                if shape.text_frame.text.strip():
                    lines.append(budget.text(shape.text_frame.text))
            if getattr(shape, "has_table", False) and shape.has_table:
                for row in shape.table.rows:
                    budget.cell()
                    texts = []
                    for cell in row.cells:
                        budget.cell()
                        _count_paragraphs(cell.text_frame, budget)
                        texts.append(budget.text(cell.text))
                    lines.append(" | ".join(texts))
            if shape.shape_type == 6:                       # group
                walk(shape.shapes, depth + 1)

    for slide in prs.slides:
        walk(slide.shapes, 0)
        if slide.has_notes_slide and slide.notes_slide.notes_text_frame is not None:
            _count_paragraphs(slide.notes_slide.notes_text_frame, budget)
            notes = slide.notes_slide.notes_text_frame.text
            if notes.strip():
                lines.append(budget.text(notes))
    return "\n".join(lines)


def xlsx_text(data: bytes, budget: Budget) -> str:
    import openpyxl
    workbook = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    lines: list[str] = []
    try:
        for sheet in workbook.worksheets:
            if sheet.sheet_state != "visible":
                continue
            # the <dimension> in the file is only a claim: A1:XFD1048576 would pad every row to 16,384 cells
            sheet.reset_dimensions()
            for row in sheet.iter_rows(values_only=True):
                budget.cell(max(len(row), 1))
                cells = []
                for v in row:
                    if v is None:
                        continue
                    text = str(v).strip()
                    if text:
                        cells.append(budget.text(text))
                if cells:
                    lines.append(" | ".join(cells))
    finally:
        workbook.close()
    return "\n".join(lines)


def office_text(data: bytes, ext: str, max_chars: int, max_cells: int) -> str:
    budget = Budget(max_chars=max_chars, max_cells=max_cells)
    readers = {".docx": docx_text, ".pptx": pptx_text, ".xlsx": xlsx_text}
    if ext not in readers:
        raise ValueError(f"unsupported extension {ext}")
    return readers[ext](data, budget)


def pdf_pages_text(data: bytes, max_pages: int, max_stream_bytes: int, max_chars: int) -> str:
    """pdf_text with the number of pages on a line of its own before the text."""
    outcome = _parse_pdf(data, max_pages, max_stream_bytes, max_chars)
    return f"{outcome.pages}\n{outcome.text or ''}"


def pdf_text(data: bytes, max_pages: int, max_stream_bytes: int, max_chars: int) -> str:
    """Text of a PDF with the page and decompression limits of config/extract.toml (extract.parse_pdf does the
    work). Over the page limit is LimitExceeded("pages"); over another limit or more than max_chars is a limit too."""
    return _parse_pdf(data, max_pages, max_stream_bytes, max_chars).text or ""


def _parse_pdf(data: bytes, max_pages: int, max_stream_bytes: int, max_chars: int):
    from mir.extract import PdfLimitError, parse_pdf
    try:
        outcome = parse_pdf(data, "upload://", max_pages=max_pages, max_stream_bytes=max_stream_bytes)
    except PdfLimitError as exc:
        raise LimitExceeded("pages" if "pages (limit" in str(exc) else "stream") from None
    if len(outcome.text or "") > max_chars:
        raise LimitExceeded("chars")
    return outcome


# ---------- PDF document properties (Confidential check) ----------

XMP_ENCODINGS = ("utf-8", "utf-16-le", "utf-16-be", "utf-32-le", "utf-32-be", "big5")
XMP_FLATE_NAMES = ("/FlateDecode", "/Fl")


def xmp_confidential_label(raw: bytes) -> str | None:
    """The XMP packet as bytes, searched as plain text (no XML parser, no tag or namespace logic: whatever the
    packet looks like, a confidential word anywhere in it is a hit). The bytes are read every plausible way (UTF-8,
    UTF-16 and UTF-32 either order, Big5), then HTML entities (&#105; and the like) are decoded and CDATA markers
    removed. Every step is linear in the packet size (at most 1 MiB)."""
    for enc in XMP_ENCODINGS:
        text = raw.decode(enc, errors="ignore")
        if CONFIDENTIAL.search(text):
            return "XMP"
        for _ in range(3):                                 # &amp;#105; (escaped twice) too
            text = html.unescape(text).replace("<![CDATA[", "").replace("]]>", "")
            if CONFIDENTIAL.search(text):
                return "XMP"
    return None


def _resolved(value):
    return value.get_object() if hasattr(value, "get_object") else value


def _flate_exact(stream, stored: bytes) -> bytes:
    """The /Metadata stream bytes. Accepted: no filter at all, or exactly /FlateDecode (or /Fl, or a one-element
    array of it) with no /DecodeParms, inflated strictly (at most XMP_MAX_BYTES + 1, must reach the end of the
    deflate stream). Anything else raises LimitExceeded("xmp"): it is never handed to pypdf's decoders."""
    if "/DecodeParms" in stream or "/DP" in stream or "/F" in stream:
        raise LimitExceeded("xmp")
    filt = _resolved(stream["/Filter"]) if "/Filter" in stream else None
    if isinstance(filt, list):
        filt = [_resolved(item) for item in filt]
        if len(filt) > 1:
            raise LimitExceeded("xmp")
        filt = filt[0] if filt else None
    if filt is None:
        return stored
    if str(filt) not in XMP_FLATE_NAMES:
        raise LimitExceeded("xmp")
    inflater = zlib.decompressobj()
    raw = inflater.decompress(stored, XMP_MAX_BYTES + 1)           # zlib.error: damaged, the caller rejects
    if len(raw) <= XMP_MAX_BYTES and not inflater.eof:
        raise zlib.error("truncated deflate stream")
    return raw


def _xmp_bytes(reader) -> bytes | None:
    """The /Metadata (XMP) stream of the catalog, at most XMP_MAX_BYTES. A catalog without /Metadata gives None.
    A /Metadata that is there but cannot be read strictly (see _flate_exact; too large, broken, unreadable) raises
    LimitExceeded("xmp"): the file could not be checked, so it is not accepted."""
    try:
        meta = reader.trailer["/Root"].get("/Metadata")
    except Exception:  # noqa: BLE001 - no readable catalog: the structure step rejects a damaged PDF later
        return None
    if meta is None:
        return None
    try:
        stream = meta.get_object()
        stored = getattr(stream, "_data", b"") or b""
        if len(stored) > XMP_MAX_BYTES:
            raise LimitExceeded("xmp")
        raw = _flate_exact(stream, stored)
    except LimitExceeded:
        raise
    except Exception:  # noqa: BLE001 - a bad filter, a missing object, a damaged deflate stream ...: fail closed
        raise LimitExceeded("xmp") from None
    if len(raw) > XMP_MAX_BYTES:
        raise LimitExceeded("xmp")
    return bytes(raw)


def pdf_confidential_property(data: bytes) -> str | None:
    """Label of the first PDF property that says confidential, else None: the Info dictionary (Title, Subject,
    Keywords, MSIP_Label_*_Name) and the XMP metadata stream. A PDF pypdf cannot read gives None: the structure step
    rejects it later. An XMP stream over 1 MiB raises LimitExceeded (the file is not accepted unchecked)."""
    try:
        from pypdf import PdfReader
        reader = PdfReader(io.BytesIO(data))
    except Exception:  # noqa: BLE001 - see docstring
        return None
    try:
        if reader.is_encrypted and not reader.decrypt(""):
            return None                    # needs a password: the structure step answers "encrypted"
    except Exception:  # noqa: BLE001 - same
        return None
    try:
        meta = reader.metadata
        if meta:
            for key, label in (("/Title", "Title"), ("/Subject", "Subject"), ("/Keywords", "Keywords")):
                if CONFIDENTIAL.search(str(meta.get(key) or "")):
                    return label
            for key in list(meta.keys()):                  # Microsoft Purview sensitivity label (MSIP_Label_..._Name)
                if MSIP_NAME.match(str(key).lstrip("/")) and CONFIDENTIAL.search(str(meta.get(key) or "")):
                    return "MSIP Label"
    except Exception:  # noqa: BLE001 - the Info dictionary is there but unreadable: not checked, so not accepted
        raise LimitExceeded("info") from None
    raw = _xmp_bytes(reader)
    return xmp_confidential_label(raw) if raw else None


# ---------- the child process ----------

def _apply_memory_limit(max_bytes: int) -> None:
    """Address-space limit of this (child) process. POSIX only; same rules as extract._apply_memory_limit."""
    if not max_bytes or os.name != "posix":
        return
    try:
        import resource
        _soft, hard = resource.getrlimit(resource.RLIMIT_AS)
        limit = max_bytes if hard == resource.RLIM_INFINITY else min(max_bytes, hard)
        resource.setrlimit(resource.RLIMIT_AS, (limit, limit))
    except (ValueError, OSError):
        pass


def _run_op(op: str, data: bytes, params: dict):
    if op == "office_text":
        return office_text(data, params["ext"], params["max_chars"], params["max_cells"])
    if op == "pdf_property":
        return pdf_confidential_property(data)
    if op == "pdf_text":
        return pdf_text(data, params["max_pages"], params["max_stream_bytes"], params["max_chars"])
    if op == "pdf_pages_text":
        return pdf_pages_text(data, params["max_pages"], params["max_stream_bytes"], params["max_chars"])
    raise ValueError(f"unknown operation {op}")


def _scrub_environment() -> None:
    """The child parses a hostile file and needs no secret: API keys, the session pepper and the login hash that
    the parent loaded from .env are removed from its environment before anything is parsed."""
    for name in [n for n in os.environ if SECRET_NAME.search(n)]:
        os.environ.pop(name, None)


def encode_reply(kind: str, value) -> bytes:
    """What the child sends: JSON only, never a pickle (the parent must not unpickle bytes from a process that is
    parsing a hostile file). A lone surrogate cannot be written as UTF-8 and becomes '?'."""
    return json.dumps([kind, value], ensure_ascii=False).encode("utf-8", "replace")


def decode_reply(raw: bytes) -> tuple[str, str | None]:
    """Parse and check what the child sent: [kind, value], kind one of REPLY_KINDS, value a string (or None for
    a successful property check that found nothing). Anything else raises IsolatedFailure("error")."""
    try:
        reply = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError, RecursionError):
        raise IsolatedFailure("error", "bad reply from the child") from None
    if (not isinstance(reply, list) or len(reply) != 2 or reply[0] not in REPLY_KINDS
            or not (isinstance(reply[1], str) or (reply[1] is None and reply[0] == "ok"))):
        raise IsolatedFailure("error", "bad reply from the child")
    return reply[0], reply[1]


def _worker(conn, op: str, data: bytes, params: dict, max_memory_bytes: int) -> None:
    try:
        try:
            _scrub_environment()
            _apply_memory_limit(max_memory_bytes)
            reply = ("ok", _run_op(op, data, params))
        except LimitExceeded as exc:
            reply = ("limit", str(exc))
        except MemoryError:
            reply = ("memory", "")
        except Exception as exc:  # noqa: BLE001 - reported to the parent as a failure kind
            kind = "password" if "password" in str(exc).lower() or "encrypted" in str(exc).lower() else "error"
            reply = (kind, f"{type(exc).__name__}")
        conn.send_bytes(encode_reply(*reply))
    finally:
        conn.close()


def _reply_limit(params: dict) -> int:
    """Most bytes the parent reads from the child: the text limit in UTF-8 plus the line breaks, plus some room."""
    return 4 * (int(params.get("max_chars", 0)) + int(params.get("max_cells", 0))) + 64 * 1024


def run_isolated(op: str, data: bytes, params: dict, *, timeout: float, memory_mb: float):
    """Run one operation in a child process and return its result. Raises IsolatedFailure(kind) when the child
    could not be started (spawn), timed out, ran out of memory, died, hit a limit or could not read the file.
    The child answers with JSON bytes only; the parent never unpickles anything it sends."""
    receiver = sender = proc = None
    try:
        ctx = multiprocessing.get_context("spawn")
        receiver, sender = ctx.Pipe(duplex=False)
        proc = ctx.Process(target=_worker, daemon=True, args=(sender, op, data, params, int(memory_mb * MIB)))
        proc.start()
    except Exception as exc:  # noqa: BLE001 - OSError (no memory, no handles), a refused spawn ...
        for end in (receiver, sender):
            if end is not None:
                end.close()
        raise IsolatedFailure("spawn", f"could not start the child ({type(exc).__name__})") from None
    sender.close()
    try:
        if not receiver.poll(timeout):
            raise IsolatedFailure("timeout", f"stopped after {timeout:g}s")
        raw = receiver.recv_bytes(_reply_limit(params))
    except (EOFError, OSError):
        proc.join(5)
        raise IsolatedFailure("crash", f"child stopped unexpectedly (exit code {proc.exitcode})") from None
    finally:
        receiver.close()
        if proc.is_alive():
            proc.kill()
        proc.join(5)
    kind, value = decode_reply(raw)
    if kind != "ok":
        raise IsolatedFailure(kind, value or "")
    if op in ("office_text", "pdf_text", "pdf_pages_text") and not isinstance(value, str):
        raise IsolatedFailure("error", "bad reply from the child")
    return value
