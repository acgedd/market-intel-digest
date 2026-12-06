"""s20 upload API: POST /api/uploads and GET /api/uploads (security and edge cases).

Written before the code (AI x BDD). Test names carry the scenario number: test_uNN_... maps to U-NN in
docs/features/s20_upload.feature. No network, no real AI: the runner on app.state is replaced.
Contract: docs/planning/s20_upload_plan.md, section "API 合約".
"""

from __future__ import annotations

import io
import tempfile
import time
from datetime import UTC, date, datetime, timedelta

import pytest
from sqlalchemy.orm import Session

from mir import db
from tests.test_curate_api import CSRF
from tests.test_pipeline import CONFIG, SUMMARY, FakeLLM, verdict
from tests.upload_support import (  # noqa: F401  (fixtures are used by name)
    FORM, FULLTEXT_MARK, LONG_TEXT, NAME_MARK, PROP_MARK, UPLOAD_URL, FailingClient, Recorder, account, activity_text,
    add_custom_properties, ai_ready, all_reports, client, make_bomb_docx, make_docx, make_pdf, make_pptx,
    make_xlsx, make_client, mir_db, ok_pdf, ole_file, post, replace_in_zip, upload_rows,
    zip_without_office_parts)

MIB = 1024 * 1024


def assert_error(r, status: int, code: str) -> dict:
    assert r.status_code == status, f"{r.status_code} {r.text[:300]}"
    body = r.json()
    assert body["code"] == code and isinstance(body["detail"], str) and body["detail"], body
    return body


def assert_nothing_created(client) -> None:
    assert all_reports(client) == []
    assert client.app.state.upload_runner.calls == []


def add_upload_row(client, rid: int, *, status: str = "processing", when: datetime | None = None, **fields) -> None:
    base = dict(id=rid, url=f"upload://{rid:064d}", title=f"Upload {rid}", source_type="upload",
                internal_only=True, library="Internal Insight", status="new", upload_status=status,
                license_scope="internal", uploaded_at=when or datetime(2026, 12, 1, 10, 0, rid % 60),
                created_at=when or datetime(2026, 12, 1, 10, 0, rid % 60))
    base.update(fields)
    with Session(client.app.state.engine) as session, session.begin():
        session.add(db.Report(**base))


@pytest.fixture
def sandbox(tmp_path, monkeypatch):
    """Point the OS temp directory and the working directory at empty folders to see what is left behind."""
    tmp, cwd = tmp_path / "os-tmp", tmp_path / "cwd"
    tmp.mkdir()
    cwd.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(tmp))
    for name in ("TMP", "TEMP", "TMPDIR"):
        monkeypatch.setenv(name, str(tmp))
    monkeypatch.chdir(cwd)

    def leftovers() -> list:
        return [p for d in (tmp, cwd) for p in d.rglob("*") if p.is_file()]
    return leftovers


@pytest.fixture
def sync_runner(client):
    """The runner processes the upload at once with a fake AI client (three reports' worth of answers)."""
    fake = FakeLLM([verdict("高")] * 3, [SUMMARY] * 3)

    def run(report_id: int) -> None:
        from mir import upload
        upload.process_upload(report_id, engine=client.app.state.write_engine, client=fake, config=CONFIG)
    client.app.state.upload_runner = run
    return fake


# ---------- U-01 (backend half): the four formats ----------

OFFICE = {".pdf": ok_pdf, ".pptx": make_pptx, ".docx": make_docx, ".xlsx": make_xlsx}


@pytest.mark.parametrize("ext", sorted(OFFICE))
def test_u01_api_accepts_four_formats(client, ext):
    r = post(client, OFFICE[ext](), f"report{ext}")
    assert r.status_code == 202, r.text
    body = r.json()
    assert set(body) == {"id", "upload_status"} and body["upload_status"] == "processing"
    (report,) = all_reports(client)
    assert report.id == body["id"] and client.app.state.upload_runner.calls == [report.id]
    assert report.source_type == "upload" and report.internal_only is True and report.library == "Internal Insight"
    assert report.url.startswith("upload://") and len(report.url) == len("upload://") + 64
    assert report.content_hash == report.url.removeprefix("upload://")
    assert (report.title, report.publisher, report.published_at) == (FORM["title"], FORM["publisher"], date(2026, 6, 1))
    assert report.license_scope == FORM["license_scope"] and report.sharepoint_url is None
    assert report.upload_status == "processing" and report.uploaded_at is not None


def test_u01_api_uppercase_extension_is_fine(client):
    assert post(client, ok_pdf(), "REPORT.PDF").status_code == 202


# ---------- U-05 ----------

def test_u05_upload_cannot_move_to_public_source(client):
    rid = post(client, ok_pdf()).json()["id"]
    r = client.put(f"/api/reports/{rid}/classification", json={"library": "Public source", "category": "Technology"},
                   headers=CSRF)
    assert r.status_code == 409 and r.json() == {"detail": "這是僅限內部使用的文件，不能移到 Public source", "code": "curate.internal_only"}


# ---------- U-09 / U-10 / U-11 / U-13 Confidential ----------

NAME_CASES = [("Q3 Confidential Report.pdf", ok_pdf), ("q3-CONFIDENTIAL.pptx", make_pptx),
              ("2027 市場分析（機密）.docx", make_docx), ("極機密_競品.xlsx", make_xlsx),
              ("x cOnFiDeNtIaL.pdf", ok_pdf), (f"{NAME_MARK}-機密.pdf", ok_pdf)]


@pytest.mark.parametrize("name, build", NAME_CASES)
def test_u09_confidential_filename_rejected(client, sandbox, name, build):
    body = assert_error(post(client, build(), name), 422, "confidential_filename")
    assert "檔名" in body["detail"] and name not in body["detail"]
    assert_nothing_created(client)
    assert sandbox() == []


def test_u09_similar_word_is_not_confidential(client):
    assert post(client, ok_pdf(), "confident-market-outlook.pdf").status_code == 202


MSIP = "MSIP_Label_0a1b2c3d-1111-2222-3333-444455556666_Name"
SECRET = f"Confidential {PROP_MARK}"
PROP_CASES = [
    ("docx 標題", ".docx", lambda: make_docx(props={"title": SECRET}), "標題"),
    ("docx 主旨", ".docx", lambda: make_docx(props={"subject": f"機密 {PROP_MARK}"}), "主旨"),
    ("docx 關鍵字", ".docx", lambda: make_docx(props={"keywords": SECRET}), "關鍵字"),
    ("docx 類別", ".docx", lambda: make_docx(props={"category": SECRET}), "類別"),
    ("docx 註解", ".docx", lambda: make_docx(props={"comments": f"極機密 {PROP_MARK}"}), "註解"),
    ("docx 敏感度標籤", ".docx", lambda: make_docx(custom={MSIP: SECRET}), "敏感度標籤"),
    ("pptx 關鍵字", ".pptx", lambda: make_pptx(props={"keywords": SECRET}), "關鍵字"),
    ("pptx 標題", ".pptx", lambda: make_pptx(props={"title": SECRET}), "標題"),
    ("xlsx 自訂屬性", ".xlsx", lambda: make_xlsx(custom={"Project": SECRET}), "自訂屬性"),
    ("xlsx 敏感度標籤", ".xlsx", lambda: make_xlsx(custom={MSIP: SECRET}), "敏感度標籤"),
    ("pdf Subject", ".pdf", lambda: make_pdf(info={"Subject": SECRET}), "Subject"),
    ("pdf Title", ".pdf", lambda: make_pdf(info={"Title": SECRET}), "Title"),
    ("pdf Keywords", ".pdf", lambda: make_pdf(info={"Keywords": SECRET}), "Keywords"),
]


@pytest.mark.parametrize("case, ext, build, label", PROP_CASES, ids=[c[0] for c in PROP_CASES])
def test_u10_confidential_property_rejected(client, case, ext, build, label):
    r = post(client, build(), f"normal-name{ext}")
    body = assert_error(r, 422, "confidential_property")
    assert label in body["detail"] and PROP_MARK not in body["detail"]
    assert_nothing_created(client)


def test_u10_harmless_properties_pass(client):
    assert post(client, make_docx(props={"title": "Market outlook", "subject": "Switches", "keywords": "tsn"},
                                  custom={"Project": "TSN"}), "a.docx").status_code == 202


@pytest.mark.parametrize("build, name", [
    (lambda: make_docx("Confidential – licensed to Moxa. " + LONG_TEXT, footer="Confidential – licensed to Moxa"), "a.docx"),
    (lambda: make_pdf(text="Confidential - licensed to Moxa. " + LONG_TEXT), "b.pdf"),
    (lambda: make_pptx("Confidential - licensed to Moxa. " + LONG_TEXT), "c.pptx"),
    (lambda: make_xlsx([["Confidential - licensed to Moxa. " + LONG_TEXT]]), "d.xlsx")])
def test_u11_body_text_with_confidential_uploads(client, build, name):
    r = post(client, build(), name)
    assert r.status_code == 202, r.text


def test_u13_rejection_log_has_no_secrets(client):
    r = post(client, make_docx(props={"title": SECRET}, body=LONG_TEXT), f"{NAME_MARK}.docx")
    assert r.status_code == 422                                   # filename is what is checked first
    r2 = post(client, make_docx(props={"title": SECRET}), "plain.docx")
    assert_error(r2, 422, "confidential_property")
    rows = upload_rows(client)
    assert len(rows) == 2 and all("拒絕：標示機密" in (row.reason or "") for row in rows)
    text = activity_text(client)
    for secret in (NAME_MARK, PROP_MARK, FULLTEXT_MARK, "plain.docx", "Confidential"):
        assert secret not in text, secret


# ---------- U-12 / U-14 / U-15 / U-16 / U-17 form checks ----------

@pytest.mark.parametrize("value", ["false", "", "yes", "True", "1"])
def test_u12_not_confirmed_rejected(client, value):
    assert_error(post(client, ok_pdf(), confirm_not_confidential=value), 422, "not_confirmed")
    assert_nothing_created(client)


def test_u12_confirmation_missing_rejected(client):
    assert_error(post(client, ok_pdf(), omit=("confirm_not_confidential",)), 422, "not_confirmed")
    assert_nothing_created(client)


@pytest.mark.parametrize("field", ["file", "title", "publisher", "published_at", "license_scope"])
def test_u14_required_field_missing(client, field):
    assert_error(post(client, ok_pdf(), omit=(field,)), 422, "missing_field")
    assert_nothing_created(client)


@pytest.mark.parametrize("field", ["title", "publisher", "published_at", "license_scope"])
@pytest.mark.parametrize("blank", ["", "   "])
def test_u14_required_field_blank(client, field, blank):
    assert_error(post(client, ok_pdf(), **{field: blank}), 422, "missing_field")
    assert_nothing_created(client)


def test_u14_json_body_is_not_a_form(client):
    r = client.post(UPLOAD_URL, json={"title": "x"}, headers=CSRF)
    assert r.status_code in (415, 422) and r.json().get("code") in ("missing_field", "invalid_field", "unsupported_type")
    assert_nothing_created(client)


def test_u14_bad_date_format(client):
    for bad in ("2026/06/01", "June 1", "2026-13-40", "20260601"):
        assert_error(post(client, ok_pdf(), published_at=bad), 422, "invalid_field")
    assert_nothing_created(client)


def test_u15_future_date_rejected(client):
    tomorrow_plus = (datetime.now(UTC).date() + timedelta(days=2)).isoformat()
    body = assert_error(post(client, ok_pdf(), published_at=tomorrow_plus), 422, "future_date")
    assert "今天" in body["detail"]
    assert_nothing_created(client)


def test_u15_old_date_is_fine(client):
    assert post(client, ok_pdf(), published_at="1999-01-01").status_code == 202


def test_u16_license_scope_limit(client):
    body = assert_error(post(client, ok_pdf(), license_scope="授" * 501), 422, "invalid_field")
    assert "500" in body["detail"]
    assert_nothing_created(client)
    assert post(client, ok_pdf(1), license_scope="授" * 500).status_code == 202


@pytest.mark.parametrize("link", [
    "http://contoso.sharepoint.com/a.pdf", "https://example.com/report.pdf",
    "https://sharepoint.com.evil.example/a.pdf", "javascript:alert(1)", "https://notsharepoint.com/a",
    "https://contoso.sharepoint.com@evil.example/a", "https://evil.example/?u=contoso.sharepoint.com",
    "ftp://contoso.sharepoint.com/a", "//contoso.sharepoint.com/a", "https://evil.example\\@contoso.sharepoint.com/"])
def test_u17_sharepoint_link_rejected(client, link):
    body = assert_error(post(client, ok_pdf(), sharepoint_url=link), 422, "bad_sharepoint_url")
    assert "sharepoint.com" in body["detail"]
    assert_nothing_created(client)


@pytest.mark.parametrize("link", ["https://contoso.sharepoint.com/a.pdf", "https://sharepoint.com/x",
                                  "https://Contoso.SharePoint.com/sites/a%20b?x=1", "https://a.b.sharepoint.com/"])
def test_u17_sharepoint_link_accepted(client, link):
    r = post(client, ok_pdf(), sharepoint_url=link)
    assert r.status_code == 202, r.text
    assert all_reports(client)[0].sharepoint_url == link


def test_u17_empty_sharepoint_link_is_none(client):
    assert post(client, ok_pdf(), sharepoint_url="").status_code == 202
    assert all_reports(client)[0].sharepoint_url is None


# ---------- U-18 / U-19 size ----------

def test_u18_over_75_mb_rejected(client):
    body = assert_error(post(client, b"%PDF-1.4\n" + bytes(76 * MIB)), 413, "too_large")
    assert "75" in body["detail"]
    assert_nothing_created(client)


def test_u19_large_but_allowed_pdf(client):
    data = make_pdf(pad=72_000_000)                               # about 69 MiB, under both readings of 75 MB
    assert len(data) < 75_000_000
    r = post(client, data)
    assert r.status_code == 202, r.text[:300]


# ---------- U-20 / U-21 type ----------

@pytest.mark.parametrize("name, code", [
    ("notes.txt", "unsupported_type"), ("report.zip", "unsupported_type"), ("setup.exe", "unsupported_type"),
    ("noextension", "unsupported_type"), ("a.pdf.exe", "unsupported_type"), ("a.docx.zip", "unsupported_type"),
    ("old.doc", "old_format"), ("old.ppt", "old_format"), ("old.xls", "old_format"), ("OLD.DOC", "old_format"),
    ("macro.docm", "macro"), ("macro.pptm", "macro"), ("macro.xlsm", "macro")])
def test_u20_unsupported_formats(client, name, code):
    body = assert_error(post(client, b"some bytes " * 50, name), 415, code)
    hints = {"old_format": "另存", "macro": "巨集", "unsupported_type": "PDF"}
    assert hints[code] in body["detail"]
    assert_nothing_created(client)


def test_u20_old_format_names_the_new_extension(client):
    assert ".docx" in post(client, ole_file(encrypted=False), "old.doc").json()["detail"]
    assert ".pptx" in post(client, ole_file(encrypted=False), "old.ppt").json()["detail"]
    assert ".xlsx" in post(client, ole_file(encrypted=False), "old.xls").json()["detail"]


def test_u20_macro_enabled_content_with_normal_extension(client):
    data = replace_in_zip(make_docx(), "[Content_Types].xml",
                          b"wordprocessingml.document.main+xml", b"ms-word.document.macroEnabled.main+xml")
    assert_error(post(client, data, "renamed.docx"), 415, "macro")
    assert_nothing_created(client)


@pytest.mark.parametrize("ext, data", [
    (".pdf", b"MZ\x90\x00\x03\x00\x00\x00 executable " * 40), (".docx", zip_without_office_parts()),
    (".pptx", b"just plain text " * 40), (".xlsx", ok_pdf()), (".pdf", make_docx()),
    (".docx", make_pptx()), (".pptx", make_xlsx()), (".xlsx", ole_file(encrypted=False))])
def test_u21_extension_does_not_match_content(client, ext, data):
    body = assert_error(post(client, data, f"report{ext}"), 415, "type_mismatch")
    assert "不符" in body["detail"]
    assert_nothing_created(client)


# ---------- U-22 / U-23 / U-24 / U-25 / U-26 file structure ----------

@pytest.mark.parametrize("name", ["locked.docx", "locked.pptx", "locked.xlsx"])
def test_u22_password_protected_office(client, name):
    body = assert_error(post(client, ole_file(encrypted=True), name), 422, "encrypted")
    assert "密碼" in body["detail"]
    assert_nothing_created(client)


def test_u22_encrypted_pdf(client):
    body = assert_error(post(client, make_pdf(encrypt=True), "locked.pdf"), 422, "encrypted")
    assert "密碼" in body["detail"]
    assert_nothing_created(client)


@pytest.mark.parametrize("kind", ["size", "count"])
def test_u23_zip_bomb_rejected_quickly(client, kind):
    data = make_bomb_docx(kind)
    assert len(data) < 5 * MIB
    started = time.monotonic()
    assert_error(post(client, data, "bomb.docx"), 422, "bad_structure")
    assert time.monotonic() - started < 30
    assert_nothing_created(client)


def test_u23_corrupt_pdf_and_office_are_bad_structure(client):
    assert_error(post(client, b"%PDF-1.4\n" + b"garbage " * 100, "broken.pdf"), 422, "bad_structure")
    assert_nothing_created(client)


def test_u24_301_pages_rejected_300_allowed(client):
    body = assert_error(post(client, make_pdf(pages=301, text="Page text about industrial Ethernet. " * 3),
                             "long.pdf"), 422, "too_many_pages")
    assert "300" in body["detail"]
    assert_nothing_created(client)
    assert post(client, make_pdf(pages=300, text="Page text about industrial Ethernet. " * 3),
                "ok.pdf").status_code == 202


def test_u25_scanned_pdf_has_no_text(client):
    body = assert_error(post(client, make_pdf(image_only=True), "scan.pdf"), 422, "no_text")
    assert "掃描" in body["detail"]
    assert_nothing_created(client)


def test_u25_short_text_office_file_has_no_text(client):
    assert_error(post(client, make_docx("Only a few words here."), "short.docx"), 422, "no_text")
    assert_error(post(client, make_xlsx([["a", 1]]), "tiny.xlsx"), 422, "no_text")
    assert_nothing_created(client)


def test_u26_empty_file(client):
    for name in ("empty.pdf", "empty.docx", "empty.txt"):
        body = assert_error(post(client, b"", name), 422, "empty")
        assert "空" in body["detail"]
    assert_nothing_created(client)


# ---------- U-27 duplicates ----------

def test_u27_same_content_twice(client):
    data = ok_pdf(7)
    first = post(client, data, "first.pdf")
    assert first.status_code == 202
    rid = first.json()["id"]
    client.app.state.upload_runner.calls.clear()
    with Session(client.app.state.engine) as session, session.begin():
        session.get(db.Report, rid).upload_status = "done"        # the first one is finished
    second = post(client, data, "another-name.pdf")
    body = assert_error(second, 409, "duplicate")
    assert body["report_id"] == rid and f"#{rid}" in body["detail"] and "上傳過" in body["detail"]
    assert len(all_reports(client)) == 1 and client.app.state.upload_runner.calls == []


def test_u27_different_content_is_not_a_duplicate(client):
    first = post(client, ok_pdf(1))
    with Session(client.app.state.engine) as session, session.begin():
        session.get(db.Report, first.json()["id"]).upload_status = "done"
    assert post(client, ok_pdf(2)).status_code == 202


# ---------- U-28 odd filenames ----------

ODD_NAMES = ["../../etc/evil.pdf", "..\\..\\windows\\evil.pdf", "a\x00b\x07c.pdf", ("x" * 400) + ".pdf",
             "C:\\temp\\evil.pdf", "/etc/passwd.pdf", "con.pdf", "  .pdf", "evil.pdf\r\nSet-Cookie: a=b"]


@pytest.mark.parametrize("name", ODD_NAMES, ids=[str(i) for i in range(len(ODD_NAMES))])
def test_u28_odd_filenames_are_harmless(client, tmp_path, sandbox, name):
    r = post(client, ok_pdf(), name)
    assert r.status_code in (202, 415, 422), r.text[:200]
    text = activity_text(client) + r.text
    assert "../" not in text and "..\\" not in text and "\x00" not in text and "\x07" not in text
    assert not list(tmp_path.rglob("evil.pdf")) and not list(tmp_path.rglob("passwd*"))
    assert sandbox() == []


# ---------- U-29 / U-30 / U-31 server state ----------

def test_u29_previous_upload_still_processing(client):
    assert post(client, ok_pdf(1)).status_code == 202
    body = assert_error(post(client, ok_pdf(2)), 409, "busy")
    assert "上一份還在處理" in body["detail"]
    assert len(all_reports(client)) == 1 and len(client.app.state.upload_runner.calls) == 1


def test_u29_a_finished_upload_does_not_block(client):
    add_upload_row(client, 1, status="done")
    add_upload_row(client, 2, status="failed", upload_error="x")
    assert post(client, ok_pdf(3)).status_code == 202


def test_u30_no_ai_key(client, monkeypatch):
    from mir import llm
    monkeypatch.setattr(llm, "has_api_key", lambda: False)
    body = assert_error(post(client, ok_pdf()), 501, "no_ai_key")
    assert "AI key" in body["detail"]
    assert_nothing_created(client)


def test_fake_ai_mode_passes_the_key_check(client, monkeypatch):
    from mir import llm
    monkeypatch.setattr(llm, "has_api_key", lambda: False)
    monkeypatch.setenv("MIR_FAKE_AI", "1")
    assert post(client, ok_pdf()).status_code == 202


def test_u31_monthly_budget_reached(client):
    with Session(client.app.state.engine) as session, session.begin():
        session.add(db.ActivityLog(step="summarize", source="claude-sonnet-5-5", cost_usd=500.0))
    body = assert_error(post(client, ok_pdf()), 429, "monthly_budget")
    assert "上限" in body["detail"]
    assert_nothing_created(client)


# ---------- check order (contract) ----------

def test_order_key_before_budget_before_busy_before_fields(client, monkeypatch):
    from mir import llm
    add_upload_row(client, 1, status="processing")
    with Session(client.app.state.engine) as session, session.begin():
        session.add(db.ActivityLog(step="summarize", source="claude-sonnet-5-5", cost_usd=500.0))
    monkeypatch.setattr(llm, "has_api_key", lambda: False)
    assert_error(post(client, ok_pdf(), omit=("title",)), 501, "no_ai_key")
    monkeypatch.setattr(llm, "has_api_key", lambda: True)
    assert_error(post(client, ok_pdf(), omit=("title",)), 429, "monthly_budget")
    with Session(client.app.state.engine) as session, session.begin():
        session.query(db.ActivityLog).delete()
    assert_error(post(client, ok_pdf(), omit=("title",)), 409, "busy")


def test_order_fields_before_file_checks(client):
    assert_error(post(client, b"x", "notes.txt", omit=("title",)), 422, "missing_field")
    assert_error(post(client, b"x", "notes.txt", confirm_not_confidential="false"), 422, "not_confirmed")


def test_order_extension_before_confidential_name(client):
    assert_error(post(client, b"x" * 100, "Confidential.txt"), 415, "unsupported_type")
    assert_error(post(client, b"x" * 100, "Confidential.docx"), 415, "type_mismatch")


def test_order_confidential_before_structure(client):
    cases = [(make_pdf(pages=301, info={"Subject": SECRET}), "a.pdf"), (make_pdf(image_only=True, info={"Title": SECRET}), "b.pdf")]
    for data, name in cases:
        assert_error(post(client, data, name), 422, "confidential_property")
    assert_error(post(client, make_pdf(pages=301), "機密.pdf"), 422, "confidential_filename")


# ---------- U-32 / U-33 processing ----------

def test_u33_no_original_file_left_after_success(client, sandbox, sync_runner):
    r = post(client, make_docx(), "kept.docx")
    assert r.status_code == 202
    assert sandbox() == []


@pytest.mark.parametrize("data, name, status", [
    (b"", "empty.pdf", 422), (b"MZ" * 100, "x.pdf", 415), (make_pdf(encrypt=True), "e.pdf", 422),
    (make_pdf(image_only=True), "scan.pdf", 422), (make_bomb_docx("count"), "bomb.docx", 422),
    (make_docx(props={"title": SECRET}), "c.docx", 422)])
def test_u33_no_original_file_left_after_rejection(client, sandbox, data, name, status):
    assert post(client, data, name).status_code == status
    assert sandbox() == []


def test_u33_no_original_file_left_after_ai_failure(client, sandbox):
    from mir import upload
    bad = FailingClient()
    client.app.state.upload_runner = lambda rid: upload.process_upload(
        rid, engine=client.app.state.write_engine, client=bad, config=CONFIG)
    assert post(client, make_docx(), "kept.docx").status_code == 202
    assert sandbox() == []


# ---------- U-34 list ----------

def test_u34_list_latest_20_newest_first(client):
    for i in range(1, 26):
        add_upload_row(client, i, status="done", when=datetime(2026, 12, 1, 10, 0) + timedelta(minutes=i))
    r = client.get(UPLOAD_URL)
    assert r.status_code == 200
    items = r.json()["items"]
    assert [x["id"] for x in items] == list(range(25, 5, -1))
    assert set(items[0]) == {"id", "title", "uploaded_at", "upload_status", "upload_error"}
    assert items[0]["uploaded_at"] == "2026-12-01T10:25:00Z" and items[0]["upload_status"] == "done"


def test_u34_list_shows_status_and_error_and_skips_other_reports(client):
    add_upload_row(client, 1, status="processing")
    add_upload_row(client, 2, status="failed", upload_error="AI 回錯誤：boom")
    with Session(client.app.state.engine) as session, session.begin():
        session.add(db.Report(id=3, url="https://example.com/auto", title="Auto", status="summarized"))
    items = {x["id"]: x for x in client.get(UPLOAD_URL).json()["items"]}
    assert set(items) == {1, 2}
    assert items[1]["upload_status"] == "processing" and items[1]["upload_error"] is None
    assert items[2]["upload_status"] == "failed" and items[2]["upload_error"] == "AI 回錯誤：boom"


def test_u34_list_empty(client):
    assert client.get(UPLOAD_URL).json() == {"items": []}


# ---------- U-35 / U-36 login and CSRF ----------

def test_u35_needs_login(make_client):
    c = make_client(log_in=False)
    c.app.state.upload_runner = Recorder()
    for headers in (CSRF, {}):
        assert post(c, ok_pdf(), headers=headers).status_code == 401
    assert c.get(UPLOAD_URL).status_code == 401
    assert_nothing_created(c)


@pytest.mark.parametrize("headers", [
    {}, {"Origin": "https://evil.example"}, {**CSRF, "Origin": "https://evil.example"},
    {**CSRF, "Origin": "http://testserver:9999"}, {"X-MIR-Request": "0"}, {**CSRF, "Referer": "https://evil.example/x"}])
def test_u36_cross_site_blocked(client, headers):
    r = post(client, ok_pdf(), headers=headers)
    assert r.status_code == 403, r.text
    assert_nothing_created(client)


def test_u36_same_origin_is_fine(client):
    assert post(client, ok_pdf(), headers={**CSRF, "Origin": "http://testserver"}).status_code == 202


# ---------- U-37 / U-38 ----------

def test_u37_no_full_text_and_no_download_route(client, sync_runner):
    rid = post(client, make_pdf(), "report.pdf").json()["id"]
    texts = [client.get(f"/api/reports/{rid}").text, client.get("/api/curation/reports").text,
             client.get(UPLOAD_URL).text, client.get(f"/api/reports/{rid}/curation").text, activity_text(client)]
    for text in texts:
        assert FULLTEXT_MARK not in text
    paths = {getattr(route, "path", "") for route in client.app.routes}
    assert {p for p in paths if "upload" in p.lower()} == {UPLOAD_URL}
    for url in (f"{UPLOAD_URL}/{rid}", f"{UPLOAD_URL}/{rid}/file", f"/api/reports/{rid}/file", f"/api/reports/{rid}/download"):
        assert client.get(url).status_code in (404, 405)


def test_u03_report_detail_has_upload_fields(client):
    rid = post(client, ok_pdf(), sharepoint_url="https://contoso.sharepoint.com/a.pdf").json()["id"]
    detail = client.get(f"/api/reports/{rid}").json()
    assert detail["source_type"] == "upload" and detail["license_scope"] == FORM["license_scope"]
    assert detail["sharepoint_url"] == "https://contoso.sharepoint.com/a.pdf"
    listed = [x for x in client.get("/api/curation/reports").json()["items"] if x["id"] == rid][0]
    assert listed["source_type"] == "upload" and listed["license_scope"] == FORM["license_scope"]


def test_u38_success_and_rejections_are_logged(client):
    post(client, ok_pdf(1), "good.pdf")
    post(client, b"x", "bad.txt")
    post(client, ok_pdf(2), "q.pdf", omit=("title",))
    rows = upload_rows(client)
    assert len(rows) >= 3 and all(r.reason for r in rows)


def test_u04_api_detail_returns_the_sharepoint_link(client):
    rid = post(client, ok_pdf(), sharepoint_url="https://contoso.sharepoint.com/").json()["id"]
    assert client.get(f"/api/reports/{rid}").json()["sharepoint_url"] == "https://contoso.sharepoint.com/"
