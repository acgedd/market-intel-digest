"""s20: the upload fixtures and the clean-up that web/e2e/upload.spec.ts depends on (tests/e2e_seed.py)."""

from __future__ import annotations

import shutil
import sqlite3
import tempfile
from pathlib import Path

import pytest

from tests.e2e_seed import PREFIX, _reports, create, make_upload_fixtures, max_activity_id, purge_uploads


def _temp_folder() -> Path:
    return Path(tempfile.mkdtemp(prefix=PREFIX))


def test_upload_fixtures_are_four_real_files_with_enough_unique_text():
    from docx import Document
    from openpyxl import load_workbook
    from pptx import Presentation
    from pypdf import PdfReader

    folder = _temp_folder()
    try:
        first = make_upload_fixtures(str(folder), "aaa111")
        second = make_upload_fixtures(str(folder), "bbb222")
        assert set(first) == {"pdf", "pptx", "docx", "xlsx"}
        texts = {
            "pdf": " ".join(p.extract_text() for p in PdfReader(first["pdf"]).pages),
            "pptx": " ".join(
                s.text_frame.text for sl in Presentation(first["pptx"]).slides for s in sl.shapes if s.has_text_frame
            ),
            "docx": " ".join(p.text for p in Document(first["docx"]).paragraphs),
            "xlsx": " ".join(str(c.value) for row in load_workbook(first["xlsx"]).active.iter_rows() for c in row),
        }
        for kind, text in texts.items():
            assert len(" ".join(text.split())) >= 200, kind
            assert "aaa111" in text and kind in text
        # another nonce gives other bytes (a repeated file would be refused as a duplicate)
        for kind in first:
            assert Path(first[kind]).read_bytes() != Path(second[kind]).read_bytes()
        assert len({Path(p).read_bytes() for p in first.values()}) == 4
    finally:
        shutil.rmtree(folder, ignore_errors=True)


def test_upload_fixtures_refuse_a_folder_outside_the_temp_test_folders(tmp_path):
    with pytest.raises(SystemExit):
        make_upload_fixtures(str(tmp_path), "x1")
    folder = _temp_folder()
    try:
        with pytest.raises(SystemExit):
            make_upload_fixtures(str(folder), "../evil")
    finally:
        shutil.rmtree(folder, ignore_errors=True)


def test_purge_uploads_with_no_uploads_only_trims_activity():
    from mir import db as mirdb

    seed = create()
    try:
        before = max_activity_id(seed["db"])
        engine = mirdb.get_engine(f"sqlite:///{Path(seed['db']).as_posix()}")
        mirdb.log_activity("extract", source="later", reason="added after the marker", engine=engine)
        engine.dispose()
        assert max_activity_id(seed["db"]) > before
        assert purge_uploads(seed["db"], before) == 0
        assert max_activity_id(seed["db"]) == before
        con = sqlite3.connect(seed["db"])
        assert con.execute("SELECT COUNT(*) FROM reports").fetchone()[0] == len(_reports())
        con.close()
    finally:
        shutil.rmtree(seed["dir"], ignore_errors=True)


def test_purge_uploads_removes_upload_reports_and_rows_pointing_at_them():
    seed = create()
    try:
        con = sqlite3.connect(seed["db"])
        if "source_type" not in [r[1] for r in con.execute("PRAGMA table_info(reports)")]:
            con.execute("ALTER TABLE reports ADD COLUMN source_type VARCHAR")
        con.execute("UPDATE reports SET source_type = 'upload' WHERE id = 3")
        con.execute("INSERT INTO report_curation (report_id, decision) VALUES (3, 'adopted')")
        con.commit()
        total = con.execute("SELECT COUNT(*) FROM reports").fetchone()[0]
        con.close()
        assert purge_uploads(seed["db"], 10**9) == 1
        con = sqlite3.connect(seed["db"])
        assert con.execute("SELECT COUNT(*) FROM reports").fetchone()[0] == total - 1
        assert con.execute("SELECT COUNT(*) FROM report_curation WHERE report_id = 3").fetchone()[0] == 0
        con.close()
    finally:
        shutil.rmtree(seed["dir"], ignore_errors=True)
