"""The zip lister of web/e2e/curate.spec.ts: it must read what the real exporter writes."""

from __future__ import annotations

import json
import subprocess
import sys
import zipfile
from datetime import datetime
from pathlib import Path

from mir import db
from mir.export import build_zip
from tests.e2e_seed import ROOT, _reports
from tests.e2e_zip_list import describe_zip


def _export(tmp_path: Path, ids_and_users: dict[int, tuple[str | None, str | None]]) -> Path:
    rows = {r["id"]: r for r in _reports()}
    pairs = []
    for rid, (library, category) in ids_and_users.items():
        pairs.append((db.Report(**rows[rid]),
                      db.ReportCuration(report_id=rid, decision="adopted", user_library=library,
                                        user_category=category, decided_by="tester",
                                        decided_at=datetime(2026, 11, 30, 3, 0))))
    out = tmp_path / "export.zip"
    out.write_bytes(build_zip(pairs, created_at=datetime(2026, 11, 30, 4, 0)).data)
    return out


def test_lists_the_real_export_with_its_folders_and_metadata_rows(tmp_path):
    path = _export(tmp_path, {4: (None, None), 10: (None, "Technology")})
    result = describe_zip(path)
    assert result["zip_error"] is None
    assert result["top_level"] == ["Public source", "metadata.csv"]
    assert {(r["id"], r["library"], r["category"]) for r in result["reports"]} == {
        (4, "Public source", "Exhibition"),
        (10, "Public source", "Technology"),     # the reclassified one is in its new folder
    }
    assert [r["title"] for r in result["reports"]] == ["E2E 04 展會回顧", "E2E 10 競爭者動態"]
    assert len(result["metadata_rows"]) == 2
    assert {row["檔案路徑"] for row in result["metadata_rows"]} == {r["path"] for r in result["reports"]}
    assert {row["編號"] for row in result["metadata_rows"]} == {"4", "10"}


def test_a_manual_library_puts_the_file_under_it(tmp_path):
    result = describe_zip(_export(tmp_path, {1: ("Internal Insight", None)}))
    assert result["top_level"] == ["Internal Insight", "metadata.csv"]
    assert result["reports"][0]["library"] == "Internal Insight"


def test_entries_that_are_not_reports_are_not_listed_as_reports(tmp_path):
    path = tmp_path / "odd.zip"
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("metadata.csv", "\ufeff編號\n1\n".encode("utf-8"))
        z.writestr("Public source/Technology/12_short-id.md", "x")       # id has fewer than 4 digits
        z.writestr("Public source/0012_no-category.md", "x")             # only two levels
        z.writestr("notes.txt", "x")
        z.writestr("Public source/Technology/0012_ok.md", "x")
    result = describe_zip(path)
    assert [r["path"] for r in result["reports"]] == ["Public source/Technology/0012_ok.md"]
    assert result["top_level"] == ["Public source", "metadata.csv", "notes.txt"]
    assert result["metadata_rows"] == [{"編號": "1"}]


def test_a_zip_without_metadata_has_no_rows(tmp_path):
    path = tmp_path / "bare.zip"
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("Public source/Market Trend/0001_a.md", "x")
    assert describe_zip(path)["metadata_rows"] == []


def test_command_line_prints_json_with_chinese_names(tmp_path):
    path = _export(tmp_path, {4: (None, None)})
    out = subprocess.run([sys.executable, str(ROOT / "tests" / "e2e_zip_list.py"), str(path)],
                         capture_output=True, check=True, cwd=ROOT).stdout.decode("utf-8")
    data = json.loads(out)
    assert data["reports"][0]["title"] == "E2E 04 展會回顧"
    assert data["top_level"] == ["Public source", "metadata.csv"]
