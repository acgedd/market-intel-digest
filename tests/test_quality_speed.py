"""The near-duplicate check compares every pair of summarized reports. Work that depends on one report only (cleaning
its whole text) must be done once per report, not once per pair: with a few hundred long texts the per-pair version
took longer than a quarter of an hour on the server, and the processing of an uploaded PDF waits for it."""
from types import SimpleNamespace

from mir import quality
from mir.quality import find_duplicates
from mir.settings import load_quality_settings

LONG = 200          # titles are shorter; texts are longer


def _report(i: int) -> SimpleNamespace:
    text = f"report {i} " + " ".join(f"word{i}x{j}" for j in range(80))
    return SimpleNamespace(id=i, title=f"Title {i}", source_domain=f"site{i}.example", extract_status="ok",
                           extracted_text=text, snippet=None, summary="s", pdf_sha256=None)


def test_each_long_text_is_cleaned_a_bounded_number_of_times(monkeypatch):
    calls: list[int] = []
    original = quality._clean

    def counting(text):
        if text and len(text) > LONG:
            calls.append(1)
        return original(text)

    monkeypatch.setattr(quality, "_clean", counting)
    reports = [_report(i) for i in range(40)]
    find_duplicates(reports, load_quality_settings())
    # once for the start of each text, once for the whole text, once for its length: linear, not 40 * 39 pairs
    assert len(calls) <= 3 * len(reports)
