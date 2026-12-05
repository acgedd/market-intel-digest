"""s20: every scenario id (U-xx) in docs/features/s20_upload.feature has at least one test.

A test covers U-07 when its name contains `u07` (pytest: def test_u07_...) or its title contains `U-07`
(Vitest and Playwright: test('U-07 ...')). Backend tests are in tests/, front-end tests in web/src and web/e2e
(written by another worker; this test fails until both sets of tests are merged).
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FEATURE = ROOT / "docs" / "features" / "s20_upload.feature"


def scenario_ids() -> list[str]:
    text = FEATURE.read_text(encoding="utf-8")
    return sorted(set(re.findall(r"^\s*場景(?:大綱)?:\s*(U-\d{2})\b", text, flags=re.MULTILINE)))


def covered_ids() -> set[str]:
    found: set[str] = set()
    for path in (ROOT / "tests").glob("test_*.py"):
        if path.name == Path(__file__).name:
            continue
        for name in re.findall(r"^\s*(?:async\s+)?def\s+(test_\w+)", path.read_text(encoding="utf-8"), flags=re.M):
            found.update(f"U-{m}" for m in re.findall(r"(?:^|_)u(\d{2})(?=_|$)", name.lower()))
    web = [p for pattern in ("src/**/*.test.ts", "src/**/*.test.tsx", "e2e/*.spec.ts")
           for p in (ROOT / "web").glob(pattern) if "node_modules" not in p.parts]
    for path in web:
        for line in path.read_text(encoding="utf-8").splitlines():
            if re.search(r"\b(test|it|describe)(\.\w+)*\s*\(", line):
                found.update(re.findall(r"\bU-\d{2}\b", line))
                found.update(f"U-{m}" for m in re.findall(r"\bu(\d{2})\b", line))
    return found


def test_feature_file_lists_39_scenarios():
    ids = scenario_ids()
    assert ids == [f"U-{n:02d}" for n in range(1, 40)], ids


def test_every_scenario_has_a_test():
    missing = [i for i in scenario_ids() if i not in covered_ids()]
    assert missing == [], f"scenarios without a test: {missing}"
