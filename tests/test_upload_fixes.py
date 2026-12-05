"""s20 fixes after review: Internal Insight stays, streamed size cap, zip limits before any read, D10 retry.

New tests only (the locked s20 tests are not changed). No network, no real AI.
"""

from __future__ import annotations

import io
import zipfile

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from mir import budget, db, quality, upload
from tests.test_curate_api import CSRF, add_report
from tests.test_pipeline import CONFIG, SUMMARY, FakeLLM, verdict
from tests.test_upload import new_upload, process, row
from tests.test_upload_api import MIB, add_upload_row, assert_error, assert_nothing_created
from tests.upload_support import (  # noqa: F401  (fixtures are used by name)
    FORM, UPLOAD_URL, FailingClient, Recorder, account, activity_text, ai_ready, all_reports, client, make_client,
    make_docx, make_pdf, mir_db, ok_pdf, post)

BOUNDARY = "mirTestBoundary7f3a"
MULTIPART = {"content-type": f"multipart/form-data; boundary={BOUNDARY}"}


def settings(**changes) -> upload.UploadSettings:
    import dataclasses
    return dataclasses.replace(upload.load_upload_settings(), **changes)


def field_part(name: str, value: str) -> bytes:
    return (f'--{BOUNDARY}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n').encode()


def form_head(*, extra_fields: int = 0) -> bytes:
    head = b"".join(field_part(k, v) for k, v in FORM.items())
    head += b"".join(field_part(f"extra{i}", "x") for i in range(extra_fields))
    return head


def file_part_start(filename: str = "report.pdf") -> bytes:
    return (f'--{BOUNDARY}\r\nContent-Disposition: form-data; name="file"; filename="{filename}"\r\n'
            "Content-Type: application/pdf\r\n\r\n").encode()


def chunked(parts):
    for part in parts:
        yield part


def chunked_post(client, parts):
    """A generator body: httpx sends it with Transfer-Encoding: chunked and no Content-Length."""
    return client.post(UPLOAD_URL, content=chunked(parts), headers={**CSRF, **MULTIPART})


# ---------- 1. Internal Insight is never overwritten ----------

def test_fix1_quality_rerun_keeps_upload_in_internal_insight(client):
    rid = new_upload(client)
    process(client, rid, FakeLLM([verdict("高")], [SUMMARY]))
    assert row(client, rid).library == "Internal Insight"
    quality.run_quality(CONFIG, engine=client.app.state.write_engine)
    assert row(client, rid).library == "Internal Insight"


def test_fix1_normal_report_still_gets_the_configured_library(client):
    add_report(client, 1, library=None, internal_only=False)
    add_report(client, 2, library=None, internal_only=True)
    quality.run_quality(CONFIG, engine=client.app.state.write_engine)
    assert row(client, 1).library == "Public source"
    assert row(client, 2).library == "Internal Insight"


# ---------- 2. size cap while streaming ----------

def test_fix2_chunked_body_over_the_cap_is_refused(client):
    def parts():
        yield form_head()
        yield file_part_start()
        for _ in range(80):                                   # 80 MiB offered, nothing declares a length
            yield bytes(MIB)

    r = client.post(UPLOAD_URL, content=parts(), headers={**CSRF, **MULTIPART})
    assert_error(r, 413, "too_large")
    assert_nothing_created(client)


def test_fix2_receive_wrapper_stops_reading_at_the_limit():
    """The wrapper counts bytes as they arrive: the body is cut off at the limit, not read to the end."""
    import asyncio

    from mir.api import routes_uploads
    pulled = []

    async def receive():
        pulled.append(1)
        return {"type": "http.request", "body": bytes(MIB), "more_body": True}

    async def drain():
        wrapped = routes_uploads._counting_receive(receive, 5 * MIB)
        for _ in range(1000):
            await wrapped()

    with pytest.raises(routes_uploads._BodyTooLarge):
        asyncio.run(drain())
    assert len(pulled) == 6                                   # five fit, the sixth passes the limit


def test_fix2_chunked_body_has_no_content_length(client, monkeypatch):
    from starlette.requests import Request
    seen = []
    original = Request.form

    def spy(self, *args, **kwargs):
        seen.append(dict(self.headers))
        return original(self, *args, **kwargs)
    monkeypatch.setattr(Request, "form", spy)
    chunked_post(client, [form_head(), file_part_start(), b"x" * 10])
    assert seen and "content-length" not in seen[0] and seen[0].get("transfer-encoding") == "chunked"


def test_fix2_chunked_small_upload_works(client):
    pdf = ok_pdf()
    parts = [form_head(), file_part_start(), pdf, f"\r\n--{BOUNDARY}--\r\n".encode()]
    r = chunked_post(client, parts)
    assert r.status_code == 202, r.text
    assert len(all_reports(client)) == 1


def test_fix2_declared_length_over_the_cap_is_refused(client):
    assert_error(post(client, b"%PDF-1.4\n" + bytes(78 * MIB)), 413, "too_large")
    assert_nothing_created(client)


def test_fix2_two_files_are_refused(client):
    body = (form_head() + file_part_start() + b"%PDF-1.4 one\r\n"
            + file_part_start("two.pdf") + b"%PDF-1.4 two\r\n" + f"--{BOUNDARY}--\r\n".encode())
    r = client.post(UPLOAD_URL, content=body, headers={**CSRF, **MULTIPART})
    assert_error(r, 400, "bad_form")
    assert_nothing_created(client)


def test_fix2_too_many_text_fields_are_refused(client):
    body = form_head(extra_fields=40) + file_part_start() + ok_pdf() + f"\r\n--{BOUNDARY}--\r\n".encode()
    r = client.post(UPLOAD_URL, content=body, headers={**CSRF, **MULTIPART})
    assert_error(r, 400, "bad_form")
    assert_nothing_created(client)


def test_fix2_the_margin_comes_from_the_config():
    s = upload.load_upload_settings()
    assert s.form_slack_mb > 0 and s.max_body_bytes == s.max_file_bytes + int(s.form_slack_mb * MIB)


# ---------- 3. zip limits before any member is read ----------

def never_open(monkeypatch):
    def refuse(self, *a, **kw):
        raise AssertionError("a zip member was read before the zip limits were checked")
    monkeypatch.setattr(zipfile.ZipFile, "open", refuse)
    monkeypatch.setattr(zipfile.ZipFile, "read", refuse)


@pytest.mark.parametrize("small", [{"max_unzipped_mb": 0.0005}, {"max_zip_entries": 2}], ids=["size", "count"])
def test_fix3_detect_kind_checks_limits_first(monkeypatch, small):
    data = make_docx()
    never_open(monkeypatch)
    with pytest.raises(upload.UploadError) as err:
        upload.detect_kind(data, ".docx", settings(**small))
    assert err.value.status == 422 and err.value.code == "bad_structure"


@pytest.mark.parametrize("small", [{"max_unzipped_mb": 0.0005}, {"max_zip_entries": 2}], ids=["size", "count"])
def test_fix3_property_check_checks_limits_first(monkeypatch, small):
    data = make_docx()
    never_open(monkeypatch)
    with pytest.raises(upload.UploadError) as err:
        upload.check_not_confidential("a.docx", data, "office", settings(**small))
    assert err.value.code == "bad_structure"


def padded(data: bytes, member: str, extra: int) -> bytes:
    """The same zip with `extra` bytes of spaces added to one member (compresses to almost nothing)."""
    src, out = zipfile.ZipFile(io.BytesIO(data)), io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as dst:
        for item in src.infolist():
            content = src.read(item.filename)
            dst.writestr(item.filename, content + b" " * extra if item.filename == member else content)
    return out.getvalue()


@pytest.mark.parametrize("member", ["[Content_Types].xml", "docProps/core.xml"])
def test_fix3_a_member_over_the_read_limit_is_rejected_not_fully_read(monkeypatch, member):
    data = padded(make_docx(), member, 50 * MIB)
    assert len(data) < MIB
    returned = []
    original = zipfile.ZipExtFile.read

    def spy(self, n=-1):
        chunk = original(self, n)
        returned.append(len(chunk))
        return chunk
    monkeypatch.setattr(zipfile.ZipExtFile, "read", spy)
    with pytest.raises(upload.UploadError) as err:
        upload.detect_kind(data, ".docx")
        upload.check_not_confidential("a.docx", data, "office")
    assert err.value.code == "bad_structure"
    assert max(returned) <= MIB + 1, "a member was decompressed past the limit"


def test_fix3_api_rejects_an_oversized_property_part(client):
    data = padded(make_docx(), "docProps/core.xml", 50 * MIB)
    assert_error(post(client, data, "padded.docx"), 422, "bad_structure")
    assert_nothing_created(client)


def test_fix3_normal_office_files_still_pass():
    assert upload.detect_kind(make_docx(), ".docx") == "office"
    upload.check_not_confidential("a.docx", make_docx(), "office")


# ---------- 4. D10: the weekly run retries failed uploads ----------

def failed_upload(client, i: int = 0) -> int:
    rid = new_upload(client, ok_pdf(i), f"r{i}.pdf")
    process(client, rid, FailingClient())
    assert row(client, rid).upload_status == "failed"
    return rid


def retry(client, ai, **kw):
    return upload.retry_failed_uploads(client.app.state.write_engine, CONFIG, ai, **kw)


def retry_rows(client):
    return [a for a in db.recent_activity(200, engine=client.app.state.engine) if a.step == "upload_retry"]


def test_fix4_low_relevance_failed_upload_is_retried_and_finishes(client):
    rid = failed_upload(client)
    ai = FakeLLM([verdict("低")], [SUMMARY])
    result = retry(client, ai)
    r = row(client, rid)
    assert (result.found, result.retried_ok, result.still_failed) == (1, 1, 0)
    assert r.upload_status == "done" and r.upload_error is None and r.summary_pending is False
    assert r.relevance_level == "低" and r.status == db.STATUS_SUMMARIZED and r.library == "Internal Insight"
    (logged,) = retry_rows(client)
    assert logged.result_count == 1 and logged.kept_count == 1 and logged.status != "error"


def test_fix4_failed_upload_that_is_already_summarized_is_only_marked_done(client):
    add_upload_row(client, 7, status="failed", summary="已有摘要", summary_pending=True, upload_error="old")
    with Session(client.app.state.write_engine) as session, session.begin():
        session.get(db.Report, 7).status = db.STATUS_SUMMARIZED
    ai = FakeLLM([], [])
    result = retry(client, ai)
    r = row(client, 7)
    assert result.marked_done == 1 and result.retried_ok == 0
    assert r.upload_status == "done" and r.upload_error is None and r.summary_pending is False
    assert ai.messages.calls == [] and ai.beta.messages.calls == []


def test_fix4_still_failing_upload_stays_failed_and_pending(client):
    rid = failed_upload(client)
    result = retry(client, FailingClient())
    r = row(client, rid)
    assert result.still_failed == 1 and result.retried_ok == 0
    assert r.upload_status == "failed" and r.summary_pending is True and r.upload_error
    (logged,) = retry_rows(client)
    assert logged.status == "error"


def test_fix4_nothing_to_retry_writes_nothing_and_calls_no_ai(client):
    new_upload(client, ok_pdf(1), "ok.pdf")                      # status processing, not failed
    ai = FakeLLM([], [])
    result = retry(client, ai)
    assert result.found == 0 and retry_rows(client) == []
    assert ai.messages.calls == []


def test_fix4_only_uploads_are_touched(client):
    add_report(client, 1, upload_status="failed", source_type="web")
    assert retry(client, FakeLLM([], [])).found == 0
    assert row(client, 1).upload_status == "failed"


def test_fix4_monthly_budget_used_up_stops_at_once(client):
    ids = [failed_upload(client, i) for i in range(3)]
    with Session(client.app.state.write_engine) as session, session.begin():
        session.add(db.ActivityLog(step="summarize", source="claude-sonnet-5-5", cost_usd=500.0))
    ai = FakeLLM([], [])
    result = retry(client, ai)
    assert result.budget_stop and result.not_tried == 3 and result.retried_ok == 0
    assert ai.messages.calls == [] and ai.beta.messages.calls == []
    assert all(row(client, i).upload_status == "failed" and row(client, i).summary_pending for i in ids)
    (logged,) = retry_rows(client)
    assert logged.status == "error" and "上限" in (logged.error or "")


def test_fix4_budget_running_out_in_the_middle_stops_the_loop(client, monkeypatch):
    ids = [failed_upload(client, i) for i in range(3)]
    calls = {"n": 0}

    def status(engine=None, now=None):
        calls["n"] += 1
        return {"month_spent_usd": 0.0, "monthly_limit_usd": 1.0, "exceeded": calls["n"] > 1}
    monkeypatch.setattr(budget, "budget_status", status)
    ai = FakeLLM([verdict("高")], [SUMMARY])
    result = retry(client, ai)
    assert result.retried_ok == 1 and result.not_tried == 2 and result.budget_stop
    assert [row(client, i).upload_status for i in ids] == ["done", "failed", "failed"]


def test_fix4_pipeline_runs_the_retry_after_its_steps(client):
    from mir.pipeline import run_pipeline
    rid = failed_upload(client)
    engine = client.app.state.write_engine
    ai = FakeLLM([verdict("低")], [SUMMARY])
    s = run_pipeline(["MT-01"], all_pending=True, engine=engine, config=CONFIG, llm_client=ai,
                     search_client=_NoSearch(), today=None)
    assert row(client, rid).upload_status == "done"
    assert s.steps[-1].name == "重試失敗的上傳" and s.failed == 0
    assert retry_rows(client)[0].run_id == s.run_id


def test_fix4_pipeline_skips_the_retry_when_a_step_stopped(client):
    from mir.pipeline import run_pipeline
    rid = failed_upload(client)
    ai = FakeLLM([], [])
    s = run_pipeline(["NOPE-99"], all_pending=True, engine=client.app.state.write_engine, config=CONFIG,
                     llm_client=ai, search_client=_NoSearch())
    assert s.failed and row(client, rid).upload_status == "failed"
    assert retry_rows(client) == [] and ai.messages.calls == []


class _NoSearch:
    def search(self, **_kw):
        return {"results": []}


# ---------- 5. runner start failure ----------

def test_fix5_runner_start_failure_returns_500_and_keeps_the_report(client):
    def broken(_report_id: int) -> None:
        raise OSError("cannot start")
    client.app.state.upload_runner = broken
    r = post(client, ok_pdf())
    body = assert_error(r, 500, "start_failed")
    (report,) = all_reports(client)
    assert body["report_id"] == report.id
    assert report.upload_status == "failed" and report.summary_pending is True and report.upload_error
    assert "cannot start" not in activity_text(client)             # only the exception type is logged
    errors = [a for a in db.recent_activity(100, engine=client.app.state.engine) if a.status == "error"]
    assert errors
    assert client.get(UPLOAD_URL).json()["items"][0]["upload_status"] == "failed"


# ---------- real-AI test 2026-12-05: the export gives an upload its SharePoint link ----------

def test_export_link_of_an_upload_is_its_sharepoint_link_or_the_no_public_link_words(client):
    import csv as csv_module
    from tests.test_curate_api import export_zip, zip_texts
    sharepoint = "https://contoso.sharepoint.com/sites/mi/study.pptx"
    add_report(client, 1, source_type="upload", url="upload://" + "c" * 64, internal_only=True,
               library="Internal Insight", sharepoint_url=sharepoint, upload_status="done", title="With Link")
    add_report(client, 2, source_type="upload", url="upload://" + "d" * 64, internal_only=True,
               library="Internal Insight", sharepoint_url=None, upload_status="done", title="Without Link")
    for rid in (1, 2):
        assert client.put(f"/api/reports/{rid}/decision", json={"decision": "adopted"}, headers=CSRF).status_code == 200
    texts = zip_texts(export_zip(client))
    meta = next(t for n, t in texts.items() if n.endswith("metadata.csv"))
    rows = {r["編號"]: r for r in csv_module.DictReader(io.StringIO(meta.lstrip("﻿")))}
    assert rows["1"]["原文連結"] == sharepoint and rows["2"]["原文連結"] == "內部購買（無公開連結）"
    md = {n: t for n, t in texts.items() if n.endswith(".md")}
    assert any(f"<{sharepoint}>" in t for t in md.values())
    assert any("內部購買（無公開連結）" in t for t in md.values())
    assert all("upload://" not in t for t in texts.values())
    assert all("沒有可用的原文連結" not in r["注意事項"] for r in rows.values())
