"""s20 test support: fixture-file builders (generated in code, nothing from disk), form helpers, fixtures.

Not a test module. test_upload.py and test_upload_api.py import from here.
No real AI, no network: the upload runner on app.state is replaced, and llm.has_api_key is faked.
"""

from __future__ import annotations

import io
import zipfile
from types import SimpleNamespace

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from mir import db, llm
from tests.test_curate_api import CSRF, account, make_client, mir_db  # noqa: F401  (fixtures)

UPLOAD_URL = "/api/uploads"
FULLTEXT_MARK = "ZQXFULLTEXTMARK"
PROP_MARK = "ZQXPROPMARK"
NAME_MARK = "ZQXNAMEMARK"
SENTENCE = ("Industrial Ethernet adoption keeps growing across factories and utilities worldwide, "
            "and managed switches are the largest product group in the market. ")
LONG_TEXT = SENTENCE * 4 + FULLTEXT_MARK                       # well over 200 characters

FORM = {"title": "Industrial Ethernet Market 2027", "publisher": "Example Research",
        "published_at": "2026-06-01", "license_scope": "Internal use by company staff only",
        "confirm_not_confidential": "true"}


# ---------- PDF (hand written) ----------

def make_pdf(*, pages: int = 1, text: str | None = None, image_only: bool = False, encrypt: bool = False,
             info: dict[str, str] | None = None, pad: int = 0) -> bytes:
    """A minimal valid PDF. info: /Title, /Subject, /Keywords values. pad: bytes of an unused stream object."""
    text = LONG_TEXT if text is None else text
    objs: dict[int, bytes] = {}
    first = 6
    kids = " ".join(f"{first + 2 * i} 0 R" for i in range(pages))
    objs[1] = b"<< /Type /Catalog /Pages 2 0 R >>"
    objs[2] = f"<< /Type /Pages /Kids [{kids}] /Count {pages} >>".encode()
    objs[3] = b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"
    fields = "".join(f"/{k} ({v}) " for k, v in (info or {}).items())
    objs[4] = f"<< /Producer (test) {fields}>>".encode()
    objs[5] = (b"<< /Filter /Standard /V 1 /R 2 /P -4 /O <" + b"00" * 32 + b"> /U <" + b"11" * 32 + b"> >>")
    stream = b"q 10 0 0 10 0 0 cm Q" if image_only else f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET".encode()
    for i in range(pages):
        n = first + 2 * i
        objs[n] = (f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents {n + 1} 0 R "
                   f"/Resources << /Font << /F1 3 0 R >> >> >>").encode()
        objs[n + 1] = b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream"
    if pad:
        objs[first + 2 * pages] = b"<< /Length %d >>\nstream\n" % pad + bytes(pad) + b"\nendstream"
    out = io.BytesIO()
    out.write(b"%PDF-1.4\n")
    offsets = {}
    for n in sorted(objs):
        offsets[n] = out.tell()
        out.write(b"%d 0 obj\n" % n + objs[n] + b"\nendobj\n")
    xref = out.tell()
    size = max(objs) + 1
    out.write(b"xref\n0 %d\n0000000000 65535 f \n" % size)
    for n in range(1, size):
        out.write(b"%010d 00000 n \n" % offsets[n])
    enc = " /Encrypt 5 0 R" if encrypt else ""
    out.write(f"trailer\n<< /Size {size} /Root 1 0 R /Info 4 0 R /ID [<{'ab' * 16}> <{'cd' * 16}>]{enc} >>\n"
              f"startxref\n{xref}\n%%EOF\n".encode())
    return out.getvalue()


# ---------- Office ----------

def add_custom_properties(data: bytes, props: dict[str, str]) -> bytes:
    """Add docProps/custom.xml (custom properties) to an Office zip."""
    src = zipfile.ZipFile(io.BytesIO(data))
    names = set(src.namelist())
    body = "".join(
        f'<property fmtid="{{D5CDD505-2E9C-101B-9397-08002B2CF9AE}}" pid="{i + 2}" name="{k}">'
        f"<vt:lpwstr>{v}</vt:lpwstr></property>" for i, (k, v) in enumerate(props.items()))
    xml = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Properties xmlns="http://schemas.openxmlformats.org/'
           'officeDocument/2006/custom-properties" xmlns:vt="http://schemas.openxmlformats.org/officeDocument/2006/'
           f'docPropsVTypes">{body}</Properties>').encode()
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as dst:
        for item in src.infolist():
            content = src.read(item.filename)
            if item.filename == "docProps/custom.xml":
                continue
            if item.filename == "[Content_Types].xml" and "docProps/custom.xml" not in names:
                content = content.replace(
                    b"</Types>", b'<Override PartName="/docProps/custom.xml" ContentType="application/vnd.'
                    b'openxmlformats-officedocument.custom-properties+xml"/></Types>')
            if item.filename == "_rels/.rels" and "docProps/custom.xml" not in names:
                content = content.replace(
                    b"</Relationships>", b'<Relationship Id="rIdCustomZ" Type="http://schemas.openxmlformats.org/'
                    b'officeDocument/2006/relationships/custom-properties" Target="docProps/custom.xml"/>'
                    b"</Relationships>")
            dst.writestr(item.filename, content)
        dst.writestr("docProps/custom.xml", xml)
    return out.getvalue()


def replace_in_zip(data: bytes, member: str, old: bytes, new: bytes) -> bytes:
    src = zipfile.ZipFile(io.BytesIO(data))
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as dst:
        for item in src.infolist():
            content = src.read(item.filename)
            dst.writestr(item.filename, content.replace(old, new) if item.filename == member else content)
    return out.getvalue()


def make_docx(body: str = LONG_TEXT, *, table: list[list[str]] | None = None, header: str | None = None,
              footer: str | None = None, props: dict[str, str] | None = None,
              custom: dict[str, str] | None = None) -> bytes:
    import docx
    d = docx.Document()
    d.add_paragraph(body)
    if table:
        t = d.add_table(rows=len(table), cols=len(table[0]))
        for r, row in enumerate(table):
            for c, cell in enumerate(row):
                t.cell(r, c).text = cell
    if header:
        d.sections[0].header.paragraphs[0].text = header
    if footer:
        d.sections[0].footer.paragraphs[0].text = footer
    for k, v in (props or {}).items():
        setattr(d.core_properties, k, v)
    buf = io.BytesIO()
    d.save(buf)
    return add_custom_properties(buf.getvalue(), custom) if custom else buf.getvalue()


def make_pptx(body: str = LONG_TEXT, *, table: list[list[str]] | None = None, notes: str | None = None,
              props: dict[str, str] | None = None, custom: dict[str, str] | None = None) -> bytes:
    from pptx import Presentation
    from pptx.util import Inches
    prs = Presentation()
    slide = prs.slides.add_slide(prs.slide_layouts[5])
    slide.shapes.title.text = "Slide title"
    box = slide.shapes.add_textbox(Inches(1), Inches(1.5), Inches(6), Inches(1))
    box.text_frame.text = body
    if table:
        shape = slide.shapes.add_table(len(table), len(table[0]), Inches(1), Inches(3), Inches(6), Inches(2))
        for r, row in enumerate(table):
            for c, cell in enumerate(row):
                shape.table.cell(r, c).text = cell
    if notes:
        slide.notes_slide.notes_text_frame.text = notes
    for k, v in (props or {}).items():
        setattr(prs.core_properties, k, v)
    buf = io.BytesIO()
    prs.save(buf)
    return add_custom_properties(buf.getvalue(), custom) if custom else buf.getvalue()


def make_xlsx(rows: list[list] | None = None, *, hidden_rows: list[list] | None = None,
              props: dict[str, str] | None = None, custom: dict[str, str] | None = None) -> bytes:
    import openpyxl
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Visible"
    for row in rows if rows is not None else [[LONG_TEXT], ["Market size", "4.2 billion"]]:
        ws.append(row)
    if hidden_rows:
        hs = wb.create_sheet("Hidden")
        for row in hidden_rows:
            hs.append(row)
        hs.sheet_state = "hidden"
    for k, v in (props or {}).items():
        setattr(wb.properties, k, v)
    buf = io.BytesIO()
    wb.save(buf)
    return add_custom_properties(buf.getvalue(), custom) if custom else buf.getvalue()


def make_bomb_docx(kind: str) -> bytes:
    """kind 'size': a few hundred KB that expands to over 300 MB. kind 'count': 5,001 tiny entries."""
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(make_docx())) as src, zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as dst:
        for item in src.infolist():
            dst.writestr(item.filename, src.read(item.filename))
        if kind == "size":
            chunk = bytes(1024 * 1024)
            with dst.open("word/bomb.bin", "w", force_zip64=True) as f:
                for _ in range(320):
                    f.write(chunk)
        else:
            for i in range(5001):
                dst.writestr(f"word/media/n{i}.txt", b"x")
    return out.getvalue()


def ole_file(*, encrypted: bool) -> bytes:
    """An OLE (CFB) container header. With encrypted=True it holds the stream names Office writes for a
    password-protected file (UTF-16LE EncryptionInfo and EncryptedPackage)."""
    head = bytes.fromhex("D0CF11E0A1B11AE1") + bytes(504)
    names = ("EncryptionInfo".encode("utf-16-le") + bytes(8) + "EncryptedPackage".encode("utf-16-le")
             if encrypted else "WordDocument".encode("utf-16-le"))
    return head + names + bytes(4096)


def zip_without_office_parts() -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("hello.txt", "just a zip file")
    return out.getvalue()


# ---------- form helpers ----------

def post(client, data: bytes | None, filename: str = "report.pdf", *, headers=CSRF, omit: tuple = (), **fields):
    """POST /api/uploads as the browser form does. `omit` drops form fields (use 'file' to drop the file)."""
    form = {**FORM, **fields}
    for name in omit:
        form.pop(name, None)
    files = None if "file" in omit or data is None else {"file": (filename, data, "application/octet-stream")}
    return client.post(UPLOAD_URL, data=form, files=files, headers=headers)


def ok_pdf(i: int = 0) -> bytes:
    """A good PDF whose bytes differ for each i (duplicate detection is by content)."""
    return make_pdf(text=LONG_TEXT + f" variant {i}")


# ---------- database helpers ----------

def all_reports(client) -> list:
    with Session(client.app.state.engine) as session:
        return list(session.scalars(select(db.Report).order_by(db.Report.id)))


def activity_text(client) -> str:
    """Every column of every activity_log row as one string (to prove nothing secret is in it)."""
    rows = db.recent_activity(1000, engine=client.app.state.engine)
    return "\n".join(" | ".join(str(getattr(r, c.name)) for c in r.__table__.columns) for r in rows)


def upload_rows(client) -> list:
    return [r for r in reversed(db.recent_activity(1000, engine=client.app.state.engine)) if r.step == "upload"]


class Recorder:
    """The replaceable upload runner: records report ids instead of starting a subprocess."""

    def __init__(self):
        self.calls: list[int] = []

    def __call__(self, report_id: int) -> None:
        self.calls.append(report_id)


# ---------- fixtures ----------

@pytest.fixture(autouse=True)
def ai_ready(monkeypatch):
    """The server has an AI key (faked; no real key anywhere) and is not in fake-AI mode."""
    monkeypatch.setattr(llm, "has_api_key", lambda: True)
    monkeypatch.delenv("MIR_FAKE_AI", raising=False)


@pytest.fixture
def client(make_client):
    c = make_client()
    c.app.state.upload_runner = Recorder()
    return c


class FailingClient:
    """An AI client whose every call fails."""

    def __init__(self, message: str = "boom-ai-error"):
        def create(**_kw):
            raise RuntimeError(message)
        self.messages = SimpleNamespace(create=create)
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=create))
