"""「已用於電子報」: every scenario id (NU-xx) in docs/features/newsletter_used.feature has at least one test.

A test covers NU-07 when its pytest name contains `nu07` (def test_nu07_...) or its Vitest/Playwright title
contains `NU-07`. Backend tests are in tests/, front-end tests in web/src and web/e2e.
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FEATURE = ROOT / "docs" / "features" / "newsletter_used.feature"


def scenario_ids() -> list[str]:
    text = FEATURE.read_text(encoding="utf-8")
    return sorted(set(re.findall(r"^\s*場景(?:大綱)?:\s*(NU-\d{2})\b", text, flags=re.MULTILINE)))


def covered_ids() -> set[str]:
    found: set[str] = set()
    for path in (ROOT / "tests").glob("test_*.py"):
        if path.name == Path(__file__).name:
            continue
        for name in re.findall(r"^\s*(?:async\s+)?def\s+(test_\w+)", path.read_text(encoding="utf-8"), flags=re.M):
            found.update(f"NU-{m}" for m in re.findall(r"(?:^|_)nu(\d{2})(?=_|$)", name.lower()))
    web = [p for pattern in ("src/**/*.test.ts", "src/**/*.test.tsx", "e2e/*.spec.ts")
           for p in (ROOT / "web").glob(pattern) if "node_modules" not in p.parts]
    for path in web:
        for line in path.read_text(encoding="utf-8").splitlines():
            if re.search(r"\b(test|it|describe)(\.\w+)*\s*\(", line):
                found.update(re.findall(r"\bNU-\d{2}\b", line))
    return found


def test_feature_file_lists_20_scenarios():
    assert scenario_ids() == [f"NU-{n:02d}" for n in range(1, 21)]


def test_every_scenario_has_a_test():
    missing = [i for i in scenario_ids() if i not in covered_ids()]
    assert missing == [], f"scenarios without a test: {missing}"
