"""Full report, parts A and B: every scenario id in docs/features/full_report.feature has at least one test.

A test covers FR-07 when its pytest name contains `fr07` (def test_fr07_...) or its Vitest/Playwright title contains
`FR-07`; the same for FP-07 and `fp07`. One pytest name may carry several ids (test_fp17_fp18_...). Backend tests are
in tests/, front-end tests in web/src and web/e2e. Part A is FR-01 ... FR-19, part B is FP-01 ... FP-30; the FG
scenarios come with part C.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
FEATURE = ROOT / "docs" / "features" / "full_report.feature"
PARTS = {"FR": 19, "FP": 30}


def scenario_ids(prefix: str = "FR") -> list[str]:
    text = FEATURE.read_text(encoding="utf-8")
    return sorted(set(re.findall(rf"^\s*場景(?:大綱)?:\s*({prefix}-\d{{2}})\b", text, flags=re.MULTILINE)))


def pytest_names() -> list[str]:
    names: list[str] = []
    for path in (ROOT / "tests").glob("test_*.py"):
        if path.name == Path(__file__).name:
            continue
        names += re.findall(r"^\s*(?:async\s+)?def\s+(test_\w+)", path.read_text(encoding="utf-8"), flags=re.M)
    return names


def covered_ids(prefix: str = "FR") -> set[str]:
    found: set[str] = set()
    low = prefix.lower()
    for name in pytest_names():
        found.update(f"{prefix}-{m}" for m in re.findall(rf"(?:^|_){low}(\d{{2}})(?=_|$)", name.lower()))
    named = re.compile(r"(?:\b(?:it|test)(?:\.\w+)*\s*\(|\)\s*\()\s*([\"'`])(" + prefix + r"-\d{2})(?!\d)")
    web = [p for pattern in ("src/**/*.test.ts", "src/**/*.test.tsx", "e2e/*.spec.ts")
           for p in (ROOT / "web").glob(pattern) if "node_modules" not in p.parts]
    for path in web:
        found.update(m.group(2) for m in named.finditer(path.read_text(encoding="utf-8")))
    return found


def backend_ids(prefix: str) -> set[str]:
    """Ids covered by a pytest name alone."""
    low = prefix.lower()
    return {f"{prefix}-{m}" for name in pytest_names()
            for m in re.findall(rf"(?:^|_){low}(\d{{2}})(?=_|$)", name.lower())}


def test_feature_file_lists_19_scenarios():
    assert scenario_ids() == [f"FR-{n:02d}" for n in range(1, 20)]


def test_every_scenario_has_a_test():
    missing = [i for i in scenario_ids() if i not in covered_ids()]
    assert missing == [], f"scenarios without a test: {missing}"


def test_feature_file_lists_30_scenarios_of_part_b():
    assert scenario_ids("FP") == [f"FP-{n:02d}" for n in range(1, 31)]


def test_every_scenario_of_part_b_has_a_test():
    missing = [i for i in scenario_ids("FP") if i not in covered_ids("FP")]
    assert missing == [], f"scenarios without a test: {missing}"


def test_every_scenario_of_part_b_has_a_backend_test():
    """Every FP scenario has something the server does (FP-23: the PDF route; FP-30: the code of the new step)."""
    missing = [i for i in scenario_ids("FP") if i not in backend_ids("FP")]
    assert missing == [], f"scenarios without a pytest: {missing}"


@pytest.mark.parametrize("prefix, count", sorted(PARTS.items()))
def test_no_test_names_a_scenario_that_does_not_exist(prefix, count):
    known = {f"{prefix}-{n:02d}" for n in range(1, count + 1)}
    assert backend_ids(prefix) <= known, sorted(backend_ids(prefix) - known)

