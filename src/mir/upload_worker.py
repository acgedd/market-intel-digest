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

import io
import multiprocessing
import os
import re
from dataclasses import dataclass

MIB = 1024 * 1024
CONFIDENTIAL = re.compile("confidential|機密", re.IGNORECASE)
MSIP_NAME = re.compile(r"^MSIP_Label_.*_Name$", re.IGNORECASE)
MAX_SHAPE_DEPTH = 40                   # nested groups in a pptx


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
    for child in document.element.body.iterchildren():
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
                    budget.cell()
                    text = budget.text("\n".join(Paragraph(p, None).text for p in tc.p_lst))
                    if text not in seen:                        # merged cells repeat
                        seen.add(text)
                        cells.append(text)
                lines.append(" | ".join(cells))
    seen_parts: set[str] = set()
    for section in document.sections:
        budget.cell()
        for part in (section.header, section.footer):
            text = budget.text("\n".join(p.text for p in part.paragraphs if p.text.strip()))
            if text and text not in seen_parts:
                seen_parts.add(text)
                lines.append(text)
    return "\n".join(line for line in lines if line.strip())


def pptx_text(data: bytes, budget: Budget) -> str:
    from pptx import Presentation
    prs = Presentation(io.BytesIO(data))
    lines: list[str] = []

    def walk(shapes, depth: int) -> None:
        if depth > MAX_SHAPE_DEPTH:
            raise LimitExceeded("depth")
        for shape in shapes:
            budget.cell()
            if getattr(shape, "has_text_frame", False) and shape.text_frame.text.strip():
                lines.append(budget.text(shape.text_frame.text))
            if getattr(shape, "has_table", False) and shape.has_table:
                for row in shape.table.rows:
                    budget.cell()
                    texts = []
                    for cell in row.cells:
                        budget.cell()
                        texts.append(budget.text(cell.text))
                    lines.append(" | ".join(texts))
            if shape.shape_type == 6:                       # group
                walk(shape.shapes, depth + 1)

    for slide in prs.slides:
        walk(slide.shapes, 0)
        if slide.has_notes_slide and slide.notes_slide.notes_text_frame is not None:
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


# ---------- PDF document properties (Confidential check) ----------

def pdf_confidential_property(data: bytes) -> str | None:
    """Label of the first PDF property that says confidential, else None. A PDF pypdf cannot read gives None:
    the structure step rejects it later."""
    try:
        from pypdf import PdfReader
        meta = PdfReader(io.BytesIO(data)).metadata
        if not meta:
            return None
        for key, label in (("/Title", "Title"), ("/Subject", "Subject"), ("/Keywords", "Keywords")):
            if CONFIDENTIAL.search(str(meta.get(key) or "")):
                return label
        for key in list(meta.keys()):                      # Microsoft Purview sensitivity label (MSIP_Label_..._Name)
            if MSIP_NAME.match(str(key).lstrip("/")) and CONFIDENTIAL.search(str(meta.get(key) or "")):
                return "MSIP Label"
    except Exception:  # noqa: BLE001 - see docstring
        return None
    return None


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
    raise ValueError(f"unknown operation {op}")


def _worker(conn, op: str, data: bytes, params: dict, max_memory_bytes: int) -> None:
    try:
        _apply_memory_limit(max_memory_bytes)
        conn.send(("ok", _run_op(op, data, params)))
    except LimitExceeded as exc:
        conn.send(("limit", str(exc)))
    except MemoryError:
        conn.send(("memory", ""))
    except Exception as exc:  # noqa: BLE001 - reported to the parent as a failure kind
        kind = "password" if "password" in str(exc).lower() or "encrypted" in str(exc).lower() else "error"
        conn.send((kind, f"{type(exc).__name__}"))
    finally:
        conn.close()


def run_isolated(op: str, data: bytes, params: dict, *, timeout: float, memory_mb: float):
    """Run one operation in a child process and return its result. Raises IsolatedFailure(kind) when the child
    timed out, ran out of memory, died, hit a limit or could not read the file."""
    ctx = multiprocessing.get_context("spawn")
    receiver, sender = ctx.Pipe(duplex=False)
    proc = ctx.Process(target=_worker, daemon=True, args=(sender, op, data, params, int(memory_mb * MIB)))
    proc.start()
    sender.close()
    try:
        if not receiver.poll(timeout):
            raise IsolatedFailure("timeout", f"stopped after {timeout:g}s")
        kind, value = receiver.recv()
    except (EOFError, OSError):
        proc.join(5)
        raise IsolatedFailure("crash", f"child stopped unexpectedly (exit code {proc.exitcode})") from None
    finally:
        receiver.close()
        if proc.is_alive():
            proc.kill()
        proc.join(5)
    if kind != "ok":
        raise IsolatedFailure(kind, value)
    return value
