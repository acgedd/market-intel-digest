"""Full report, part A: every scenario id (FR-xx) in docs/features/full_report.feature has at least one test.

A test covers FR-07 when its pytest name contains `fr07` (def test_fr07_...) or its Vitest/Playwright title contains
`FR-07`. Backend tests are in tests/, front-end tests in web/src and web/e2e. Only the FR scenarios (part A) are
checked here; the FP and FG scenarios come with parts B and C.
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FEATURE = ROOT / "docs" / "features" / "full_report.feature"


def scenario_ids() -> list[str]:
    text = FEATURE.read_text(encoding="utf-8")
    return sorted(set(re.findall(r"^\s*場景(?:大綱)?:\s*(FR-\d{2})\b", text, flags=re.MULTILINE)))


def covered_ids() -> set[str]:
    found: set[str] = set()
    for path in (ROOT / "tests").glob("test_*.py"):
        if path.name == Path(__file__).name:
            continue
        for name in re.findall(r"^\s*(?:async\s+)?def\s+(test_\w+)", path.read_text(encoding="utf-8"), flags=re.M):
            found.update(f"FR-{m}" for m in re.findall(r"(?:^|_)fr(\d{2})(?=_|$)", name.lower()))
    named = re.compile(r"(?:\b(?:it|test)(?:\.\w+)*\s*\(|\)\s*\()\s*([\"'`])(FR-\d{2})(?!\d)")
    web = [p for pattern in ("src/**/*.test.ts", "src/**/*.test.tsx", "e2e/*.spec.ts")
           for p in (ROOT / "web").glob(pattern) if "node_modules" not in p.parts]
    for path in web:
        found.update(m.group(2) for m in named.finditer(path.read_text(encoding="utf-8")))
    return found


def test_feature_file_lists_19_scenarios():
    assert scenario_ids() == [f"FR-{n:02d}" for n in range(1, 20)]


def test_every_scenario_has_a_test():
    missing = [i for i in scenario_ids() if i not in covered_ids()]
    assert missing == [], f"scenarios without a test: {missing}"
