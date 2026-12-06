"""Every scenario id (C-xx) in docs/features/csp_proxy.feature has at least one test.

A test covers C-04 when its name contains `c04` (pytest: def test_c04_...), its title contains `C-04`
(Vitest and Playwright: test('C-04 ...')), or scripts/verify_csp_browser.mjs has a step marked `C-04`
(that script runs inside scripts/verify_deploy_bundle.py --browser, against the real server in web mode).
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FEATURE = ROOT / "docs" / "features" / "csp_proxy.feature"
BROWSER_CHECK = ROOT / "scripts" / "verify_csp_browser.mjs"


def scenario_ids() -> list[str]:
    text = FEATURE.read_text(encoding="utf-8")
    return sorted(set(re.findall(r"^\s*場景(?:大綱)?:\s*(C-\d{2})\b", text, flags=re.MULTILINE)))


def covered_ids() -> dict[str, set[str]]:
    found: dict[str, set[str]] = {}

    def add(scenario: str, where: str) -> None:
        found.setdefault(scenario, set()).add(where)

    for path in (ROOT / "tests").glob("test_*.py"):
        if path.name == Path(__file__).name:
            continue
        for name in re.findall(r"^\s*(?:async\s+)?def\s+(test_\w+)", path.read_text(encoding="utf-8"), flags=re.M):
            for m in re.findall(r"(?:^|_)c(\d{2})(?=_|$)", name.lower()):
                add(f"C-{m}", "pytest")
    web = [p for pattern in ("src/**/*.test.ts", "src/**/*.test.tsx", "e2e/*.spec.ts")
           for p in (ROOT / "web").glob(pattern) if "node_modules" not in p.parts]
    for path in web:
        for line in path.read_text(encoding="utf-8").splitlines():
            if re.search(r"\b(test|it|describe)(\.\w+)*\s*\(", line):
                for m in re.findall(r"\bC-\d{2}\b", line):
                    add(m, "e2e" if path.parent.name == "e2e" else "vitest")
    for line in BROWSER_CHECK.read_text(encoding="utf-8").splitlines():
        for m in re.findall(r"\bstep\(\s*[\"'`](C-\d{2})\b", line):
            add(m, "browser-check")
    return found


def test_feature_file_lists_8_scenarios():
    assert scenario_ids() == [f"C-{n:02d}" for n in range(1, 9)]


def test_every_scenario_has_a_test():
    found = covered_ids()
    missing = [i for i in scenario_ids() if i not in found]
    assert missing == [], f"scenarios without a test: {missing}"


def test_no_test_names_an_unknown_scenario():
    unknown = sorted(set(covered_ids()) - set(scenario_ids()))
    assert unknown == [], f"tests name scenarios that are not in the feature file: {unknown}"


def test_browser_scenarios_run_in_a_real_browser():
    """C-04 needs the real server's page (the meta is added by the server); C-06 and C-07 need a real iframe."""
    found = covered_ids()
    assert "browser-check" in found.get("C-04", set())
    for scenario in ("C-06", "C-07"):
        assert "e2e" in found.get(scenario, set()), scenario
