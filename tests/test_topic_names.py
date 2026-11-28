"""Tests for the topic name file (MIR_TOPIC_NAMES).

The keyword workbook never goes to the server (user decision, 2026-11-28). Only the topic ID and the
Chinese name of each enabled topic do, in data/topic_names.json. Workbooks here are generated in tmp_path.
"""

from __future__ import annotations

import io
import json
import secrets
import tarfile

import pytest
from fastapi.testclient import TestClient

from mir import db, topic_names
from mir.api.config import PROJECT_ROOT, ApiConfigError, load_api_settings
from mir.keywords import load_keyword_config
from tests.marker_workbook import make_marker_workbook
from tests.test_api import (TEST_HASH, TEST_PEPPER, TEST_USER, FakeClock, add_report, build_app, login,
                            make_settings, mir_db, summarized)  # noqa: F401  (mir_db is a fixture)
from tests.test_deploy_bundle import bundle_tools, good_entries, make_tar

TOPICS = {"MT-08": "歐盟網路韌性法案", "TE-01": "時間敏感網路"}


def new_marker() -> str:
    return "MK" + secrets.token_hex(8).upper()


@pytest.fixture
def marker() -> str:
    return new_marker()


@pytest.fixture
def workbook(tmp_path, marker):
    return make_marker_workbook(tmp_path / "關鍵字清單 測試.xlsx", marker, TOPICS)


def generate(workbook, out) -> int:
    return bundle_tools.main(["topic-names", str(workbook), str(out)])


# ---------- (1) the file has two fields per topic and nothing else from the workbook ----------

def test_the_marker_workbook_really_carries_the_marker(workbook, marker):
    config = load_keyword_config(workbook)
    first = config.topics[0]
    assert marker in first.note and marker in first.keywords_zh and marker in first.readers
    assert config.disabled_count == 1 and marker in config.product_lines[0].name_zh


def test_generated_file_has_only_id_and_chinese_name(workbook, marker, tmp_path):
    out = tmp_path / "out" / "topic_names.json"
    assert generate(workbook, out) == 0
    data = json.loads(out.read_text(encoding="utf-8"))
    assert data == [{"id": topic_id, "name_zh": name} for topic_id, name in TOPICS.items()]
    assert marker.lower() not in out.read_text(encoding="utf-8").lower()
    assert topic_names.load_topic_names(out) == TOPICS


def test_bundle_with_the_generated_file_holds_no_other_workbook_text(workbook, marker, tmp_path):
    staging = tmp_path / "files"
    assert generate(workbook, staging / "data" / "topic_names.json") == 0
    entries = good_entries()
    del entries["data/topic_names.json"]
    source = make_tar(tmp_path / "source.tar.gz", entries)
    bundle = tmp_path / "bundle.tar.gz"
    bundle_tools.pack(bundle, [source], staging)
    assert bundle_tools.check_bundle(bundle).problems == []
    with tarfile.open(bundle) as tar:
        for member in tar:
            if member.isfile():
                data = tar.extractfile(member).read()
                assert marker.encode() not in data.upper(), member.name
        assert json.load(io.TextIOWrapper(tar.extractfile("data/topic_names.json"), "utf-8")) == [
            {"id": topic_id, "name_zh": name} for topic_id, name in TOPICS.items()]


@pytest.mark.parametrize("topics, expected", [({"MT-08": ""}, "MT-08"), ({}, "沒有任何啟用的主題")])
def test_generating_fails_loudly(topics, expected, marker, tmp_path, capsys):
    workbook = make_marker_workbook(tmp_path / "kw.xlsx", marker, topics)
    out = tmp_path / "topic_names.json"
    assert generate(workbook, out) == 1
    assert expected in capsys.readouterr().err and not out.exists()


@pytest.mark.parametrize("content", [None, b"not a workbook"])
def test_generating_from_a_missing_or_broken_workbook_fails(content, tmp_path, capsys):
    workbook = tmp_path / "kw.xlsx"
    if content is not None:
        workbook.write_bytes(content)
    out = tmp_path / "topic_names.json"
    assert generate(workbook, out) == 1
    assert "失敗" in capsys.readouterr().err and not out.exists()


# ---------- (2) and (3) the filters API ----------

def env_for(**changes) -> dict[str, str]:
    return {"MIR_ADMIN_USERNAME": TEST_USER, "MIR_ADMIN_PASSWORD_HASH": TEST_HASH,
            "MIR_SESSION_PEPPER": TEST_PEPPER} | changes


def filters_for(settings, loader) -> dict:
    app = build_app(settings, FakeClock(), [])
    app.state.keyword_loader = loader
    with TestClient(app) as client:
        assert login(client).status_code == 204
        return client.get("/api/reports/filters").json()


@pytest.fixture
def one_report(mir_db):
    add_report(db.get_engine(f"sqlite:///{mir_db.as_posix()}"), 1,
               **summarized(keyword_id="CP-02", topic_ids="CP-02,MT-08"))
    return mir_db


def test_filters_use_the_names_from_the_file(one_report, tmp_path):
    names_file = tmp_path / "topic_names.json"
    topic_names.write_topic_names(TOPICS, names_file)

    def workbook_must_not_be_read():
        raise AssertionError("with MIR_TOPIC_NAMES set the workbook is not read")

    body = filters_for(make_settings(one_report, tmp_path, topic_names_path=names_file),
                       workbook_must_not_be_read)
    assert body["warning"] is None
    assert body["topics"] == [{"id": "CP-02", "name_zh": None},
                              {"id": "MT-08", "name_zh": "歐盟網路韌性法案"},
                              {"id": "TE-01", "name_zh": "時間敏感網路"}]


def test_filters_without_the_setting_use_the_workbook_as_before(one_report, tmp_path):
    workbook = make_marker_workbook(tmp_path / "kw.xlsx", new_marker(), {"MT-08": "來自 Excel"})
    body = filters_for(make_settings(one_report, tmp_path), lambda: load_keyword_config(workbook))
    assert body["warning"] is None
    assert {"id": "MT-08", "name_zh": "來自 Excel"} in body["topics"]


def test_filters_without_the_setting_and_without_a_workbook_warn_as_before(one_report, tmp_path):
    def broken():
        raise FileNotFoundError("no workbook")

    body = filters_for(make_settings(one_report, tmp_path), broken)
    assert body["warning"] == "讀不到關鍵字清單（data/ 的 Excel），主題只列出 ID、沒有中文名稱"
    assert body["topics"] == [{"id": "CP-02", "name_zh": None}, {"id": "MT-08", "name_zh": None}]


@pytest.mark.parametrize("raw", ["", "   "])
def test_empty_setting_means_off(raw):
    assert load_api_settings(env_for(MIR_TOPIC_NAMES=raw)).topic_names_path is None
    assert load_api_settings(env_for()).topic_names_path is None


def test_setting_is_read_and_a_relative_path_starts_at_the_project_root(tmp_path, monkeypatch):
    names_file = tmp_path / "topic_names.json"
    topic_names.write_topic_names(TOPICS, names_file)
    assert load_api_settings(env_for(MIR_TOPIC_NAMES=str(names_file))).topic_names_path == names_file.resolve()
    seen = []
    monkeypatch.setattr(topic_names, "load_topic_names", lambda path: seen.append(path) or {})
    monkeypatch.chdir(tmp_path)
    settings = load_api_settings(env_for(MIR_TOPIC_NAMES="data/topic_names.json"))
    assert settings.topic_names_path == (PROJECT_ROOT / "data" / "topic_names.json").resolve()
    assert seen == [settings.topic_names_path]


# ---------- (4) a malformed file: the API refuses to start ----------

MALFORMED = {
    "missing file": None,
    "not JSON": b"{oops",
    "not UTF-8": b'[{"id": "MT-08", "name_zh": "\xff\xfe"}]',
    "not a list": b'{"MT-08": "name"}',
    "empty list": b"[]",
    "entry is not an object": b'["MT-08"]',
    "extra field": b'[{"id": "MT-08", "name_zh": "a", "note": "b"}]',
    "missing field": b'[{"id": "MT-08"}]',
    "name is not text": b'[{"id": "MT-08", "name_zh": 5}]',
    "empty id": b'[{"id": " ", "name_zh": "a"}]',
    "empty name": b'[{"id": "MT-08", "name_zh": ""}]',
    "duplicate id": b'[{"id": "MT-08", "name_zh": "a"}, {"id": "MT-08", "name_zh": "b"}]',
}


@pytest.mark.parametrize("case", MALFORMED)
def test_a_malformed_file_stops_the_api_at_start(case, mir_db, tmp_path):
    names_file = tmp_path / "topic_names.json"
    if MALFORMED[case] is not None:
        names_file.write_bytes(MALFORMED[case])
    with pytest.raises(ApiConfigError, match="MIR_TOPIC_NAMES"):
        load_api_settings(env_for(MIR_TOPIC_NAMES=str(names_file)))
    # also when the settings are built another way: the app itself does not start
    with pytest.raises(ApiConfigError, match="MIR_TOPIC_NAMES"):
        build_app(make_settings(mir_db, tmp_path, topic_names_path=names_file), FakeClock(), [])
