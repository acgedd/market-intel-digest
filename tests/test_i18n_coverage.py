"""Every scenario id (L-xx) in docs/features/i18n.feature has at least one test.

A test covers L-04 when its name contains `l04` (pytest: def test_l04_...), its title contains `L-04` (Vitest and
Playwright: test('L-04 ...') / it('L-04 ...')). Same rules as tests/test_csp_coverage.py.

L-14 (the English font) is waiting for the user to choose a font. Its test must exist but must be SKIPPED; when the font
is chosen, the skip is removed and this file's SKIPPED set is emptied.
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FEATURE = ROOT / "docs" / "features" / "i18n.feature"
SKIPPED = {"L-14"}          # waiting for the user's English font choice


def scenario_ids() -> list[str]:
    text = FEATURE.read_text(encoding="utf-8")
    return sorted(set(re.findall(r"^\s*(?:情境|場景)(?:大綱)?:\s*(L-\d{2})\b", text, flags=re.MULTILINE)))


def covered_ids() -> dict[str, set[str]]:
    found: dict[str, set[str]] = {}

    def add(scenario: str, where: str) -> None:
        found.setdefault(scenario, set()).add(where)

    for path in (ROOT / "tests").glob("test_*.py"):
        if path.name == Path(__file__).name:
            continue
        for name in re.findall(r"^\s*(?:async\s+)?def\s+(test_\w+)", path.read_text(encoding="utf-8"), flags=re.M):
            for m in re.findall(r"(?:^|_)l(\d{2})(?=_|$)", name.lower()):
                add(f"L-{m}", "pytest")
    web = [p for pattern in ("src/**/*.test.ts", "src/**/*.test.tsx", "e2e/*.spec.ts")
           for p in (ROOT / "web").glob(pattern) if "node_modules" not in p.parts]
    for path in web:
        for line in path.read_text(encoding="utf-8").splitlines():
            if re.search(r"\b(test|it|describe)(\.\w+)*\s*\(", line):
                for m in re.findall(r"\bL-\d{2}\b", line):
                    add(m, "e2e" if path.parent.name == "e2e" else "vitest")
    return found


def skipped_in_vitest(scenario: str) -> bool:
    """True when every Vitest/Playwright test of the scenario is written as .skip(...)."""
    marks = []
    for path in (ROOT / "web").glob("src/**/*.test.tsx"):
        marks += [l for l in path.read_text(encoding="utf-8").splitlines() if scenario in l and re.search(r"\b(it|test)\.", l)]
    for path in (ROOT / "web").glob("src/**/*.test.ts"):
        marks += [l for l in path.read_text(encoding="utf-8").splitlines() if scenario in l and re.search(r"\b(it|test)\.", l)]
    return bool(marks) and all(".skip(" in l for l in marks)


def test_feature_file_lists_15_scenarios():
    assert scenario_ids() == [f"L-{n:02d}" for n in range(1, 16)]


def test_every_scenario_has_a_test():
    found = covered_ids()
    missing = [i for i in scenario_ids() if i not in found]
    assert missing == [], f"scenarios without a test: {missing}"


def test_no_test_names_an_unknown_scenario():
    unknown = sorted(set(covered_ids()) - set(scenario_ids()))
    assert unknown == [], f"tests name scenarios that are not in the feature file: {unknown}"


def test_browser_scenarios_run_in_a_real_browser():
    """L-01, L-02, L-03, L-04, L-10 and L-11 are about what a browser shows: they need a Playwright test, not only Vitest."""
    found = covered_ids()
    for scenario in ("L-01", "L-02", "L-03", "L-04", "L-10", "L-11"):
        assert "e2e" in found.get(scenario, set()), scenario


def test_backend_scenarios_have_a_pytest():
    found = covered_ids()
    for scenario in ("L-06", "L-07", "L-08", "L-12"):
        assert "pytest" in found.get(scenario, set()), scenario


def test_l14_exists_and_is_skipped_until_the_user_picks_the_font():
    found = covered_ids()
    assert "L-14" in found, "write the L-14 test as a skipped test"
    assert skipped_in_vitest("L-14"), "L-14 must stay skipped until the English font is chosen (remove the skip then)"


def test_only_l14_may_be_skipped():
    for scenario in scenario_ids():
        if scenario not in SKIPPED:
            assert not skipped_in_vitest(scenario), f"{scenario} is skipped"
