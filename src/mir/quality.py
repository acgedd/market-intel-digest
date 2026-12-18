"""Quality checks by plain code (no AI, free). Run after the summary step.

For every summarized report:
1. Number check again with the current rules (e.g. English dates "11 December 2027"
   are read as 11 12 2027), so old false alarms are cleared.
2. key_numbers: only key data from the cited numbers (summarize.select_key_numbers).
   The newsletter uses this field only.
3. SharePoint category again: if the title or the first summary sentence names a
   competitor from the workbook, the report goes to Competitors.
4. 內容不足: snippet only + no key data + snippet shorter than
   config/quality.toml insufficient_snippet_chars.

For all reports still in play (status new or summarized, not judged 無關):
5. Near duplicates: similar title plus overlapping text, or one text mostly contained
   in the other (reprints, resale pages). One report per group is kept: full text over
   snippet only, original publisher over resale / reprint sites, then the lowest id.
   The others get duplicate_of = kept id. Nothing is deleted.

newsletter_eligible() is the single rule for what the newsletter may use:
relevance 高 or 中, summarized, no duplicate_of, not 內容不足.

Run: python -m mir quality
"""

from __future__ import annotations

import argparse
import difflib
import json
import re
import sys
from collections.abc import Collection
from dataclasses import dataclass, field
from types import SimpleNamespace

from sqlalchemy import select
from sqlalchemy.orm import Session

from mir.curation import adopted_report_ids
from mir.db import (BASIS_SNIPPET_ONLY, CHECK_NEEDS_REVIEW, CHECK_OK, EXTRACT_OK, PDF_SOURCE_UPLOAD, STATUS_SUMMARIZED,
                    Report, get_engine, has_pdf, init_db, lock_for_writing, log_activity, new_run_id)
from mir.keywords import KeywordConfig, load_keyword_config
from mir.settings import (QualitySettings, SummarizeSettings, load_quality_settings,
                          load_summarize_settings)
from mir.summarize import (INTERNAL_LIBRARY, OUTPUT_SPECS, REPORT_CAP_NO_REWRITE_NOTE, SNIPPET_LABEL, VAGUE_PHRASES,
                           ReaderScore, SummaryOutputV2, SummaryOutputV3, check_format, check_numbers, competitor_aliases, competitor_for,
                           main_topic_id, report_pdf_text, saved_summary_input, select_key_numbers,
                           sharepoint_category, summary_subject_texts)

STEP = "quality"
STEP_RUN = "quality_run"
NEWSLETTER_LEVELS = ("高", "中")
SHINGLE = 5
TEXT_LIMIT = 6000        # characters of each text compared for duplicates
FULL_LIMIT = 60000       # characters searched when checking whether a text is contained in another
MIN_CONTAINMENT_CHARS = 150


def newsletter_eligible(r: Report) -> bool:
    # an upload (internal purchase) is there because the client chose it: relevance is only a hint (s20 D3)
    relevant = r.source_type == "upload" or r.relevance_level in NEWSLETTER_LEVELS
    return (r.status == STATUS_SUMMARIZED and relevant
            and r.duplicate_of is None and not r.content_insufficient)


# ---------- near duplicates ----------

def _clean(text: str | None) -> str:
    return re.sub(r"\s+", " ", (text or "").lower()).strip()


def _shingles(text: str, limit: int = TEXT_LIMIT) -> set[str]:
    t = _clean(text)[:limit]
    return {t[i:i + SHINGLE] for i in range(max(0, len(t) - SHINGLE + 1))}


def _text_of(r: Report) -> str:
    return r.extracted_text if r.extract_status == EXTRACT_OK and r.extracted_text else (r.snippet or "")


def containment(a: set[str], b: set[str]) -> float:
    """Share of a's pieces found in b."""
    return len(a & b) / len(a) if a else 0.0


def title_similarity(a: str | None, b: str | None) -> float:
    a, b = _clean(a), _clean(b)
    return difflib.SequenceMatcher(None, a, b).ratio() if a and b else 0.0


def _keep_order(r: Report, settings: QualitySettings, pdf_decides: bool = False,
                adopted: Collection[int] = ()) -> tuple:
    """Lower sorts first = better to keep. pdf_decides: at least one copy has a saved PDF. The copy with the PDF is
    then the better one, unless the client adopted another."""
    full = r.extract_status == EXTRACT_OK and bool(r.extracted_text)
    return (pdf_decides and r.id not in adopted, pdf_decides and not has_pdf(r), not full, settings.is_reseller(r.source_domain), settings.is_reprint(r.source_domain),
            r.summary is None, r.id)


def find_duplicates(reports: list[Report], settings: QualitySettings,
                    adopted: Collection[int] = ()) -> dict[int, tuple[int, str]]:
    """{report id: (kept report id, reason)} for every report that is a near duplicate of a kept one.
    adopted: ids of the reports the client adopted."""
    texts = {r.id: _text_of(r) for r in reports}
    pieces = {r.id: _shingles(texts[r.id]) for r in reports}                    # start of each text
    whole = {r.id: _shingles(texts[r.id], FULL_LIMIT) for r in reports}         # for "contained in"
    lengths = {r.id: len(_clean(texts[r.id])) for r in reports}                 # once: every pair needs them
    parent = {r.id: r.id for r in reports}
    reasons: dict[frozenset, str] = {}

    def root(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for i, a in enumerate(reports):
        for b in reports[i + 1:]:
            pa, pb = pieces[a.id], pieces[b.id]
            if not pa or not pb:
                continue
            overlap = max(containment(pa, whole[b.id]), containment(pb, whole[a.id]))
            short = min(lengths[a.id], lengths[b.id])
            ts = title_similarity(a.title, b.title)
            reason = None
            if ts >= settings.title_similarity and overlap >= settings.title_content_min:
                reason = f"標題相似 {ts:.2f}、內容重疊 {overlap:.2f}"
            elif short >= MIN_CONTAINMENT_CHARS and overlap >= settings.content_containment:
                reason = f"內容重疊 {overlap:.2f}"
            if reason:
                for x in (a, b):
                    if settings.is_reseller(x.source_domain):
                        reason += f"（{x.source_domain} 是轉售網站）"
                    elif settings.is_reprint(x.source_domain):
                        reason += f"（{x.source_domain} 是轉載網站）"
                reasons[frozenset((a.id, b.id))] = reason
                parent[root(a.id)] = root(b.id)

    groups: dict[int, list[Report]] = {}
    for r in reports:
        groups.setdefault(root(r.id), []).append(r)
    out: dict[int, tuple[int, str]] = {}
    for members in groups.values():
        if len(members) < 2:
            continue
        with_pdf = any(has_pdf(r) for r in members)
        keep = min(members, key=lambda r: _keep_order(r, settings, with_pdf, adopted))
        for r in members:
            if r.id == keep.id:
                continue
            reason = reasons.get(frozenset((r.id, keep.id))) or next(
                (v for k, v in reasons.items() if r.id in k), "同一組近似重複")
            out[r.id] = (keep.id, reason)
    return out


# ---------- run ----------

@dataclass
class QualitySummary:
    run_id: str
    rechecked: list[tuple[int, str, str]] = field(default_factory=list)       # id, old, new
    recategorized: list[tuple[int, str, str]] = field(default_factory=list)   # id, old, new
    duplicates: dict[int, tuple[int, str]] = field(default_factory=dict)
    insufficient: list[int] = field(default_factory=list)
    key_number_counts: dict[int, int] = field(default_factory=dict)


def _stored_output(r: Report) -> SimpleNamespace:
    summary = (r.summary or "").removeprefix(SNIPPET_LABEL)
    return SimpleNamespace(
        summary=summary,
        key_points=json.loads(r.key_points or "[]"),
        cited_numbers=[SimpleNamespace(**c) for c in json.loads(r.cited_numbers or "[]")],
        readers=[SimpleNamespace(reason=x.get("reason", "")) for x in json.loads(r.readers or "[]")],
    )


def _format_problems(r: Report) -> list[str]:
    """summarize_v2/v3 format rules (length, reader scores, primary reader) on the stored summary.

    Without this, a re-check here would turn a summary that still broke these rules after its
    rewrite back to "ok" because only numbers were checked.
    """
    model = OUTPUT_SPECS.get(r.summary_prompt_version or "", (None,))[0]
    if model is None or not issubclass(model, SummaryOutputV2):
        return []
    readers = [ReaderScore.model_construct(reader=x.get("reader"), score=x.get("score"),
                                           reason=x.get("reason", ""))
               for x in json.loads(r.readers or "[]")]
    fields = {"summary": (r.summary or "").removeprefix(SNIPPET_LABEL), "readers": readers}
    if issubclass(model, SummaryOutputV3):
        fields["primary_reader"] = r.primary_reader
    out = model.model_construct(**fields)
    vague = () if issubclass(model, SummaryOutputV3) else VAGUE_PHRASES
    return check_format(out, vague)


def _kept_notes(r: Report, problems: list[str]) -> list[str]:
    """What this check cannot find out again: the summary step could not afford a rewrite of a report read from a
    long PDF. The note (and with it 需人工確認) stays while the problem it was about is still there: a number or
    format problem, or the banned phrases that only reader_reason_flag knows of."""
    if REPORT_CAP_NO_REWRITE_NOTE not in (r.summary_check_note or ""):
        return []
    still = problems or REPORT_CAP_NO_REWRITE_NOTE in (r.reader_reason_flag or "")
    return [REPORT_CAP_NO_REWRITE_NOTE] if still else []


def _drop_rewritten(session: Session, summarized: list[Report], s: QualitySummary,
                    logs: list[tuple[Report, str]]) -> None:
    """Takes the write lock and forgets what was found out about every summary that was written again
    or cleared since it was read (by the process of an uploaded PDF, by a summary run): it belongs to a text that is gone.
    Whoever wrote the new summary checks it, and so does the next run."""
    lock_for_writing(session)
    now = dict(session.execute(select(Report.id, Report.summarized_at).where(Report.status == STATUS_SUMMARIZED)).all())
    for r in summarized:
        if r.id in now and now[r.id] == r.summarized_at:
            continue
        rid = r.id
        session.expire(r)                       # the changes made here are dropped, the new values are read
        logs[:] = [x for x in logs if x[0] is not r]
        s.rechecked[:] = [x for x in s.rechecked if x[0] != rid]
        s.recategorized[:] = [x for x in s.recategorized if x[0] != rid]
        s.insufficient[:] = [x for x in s.insufficient if x != rid]
        s.key_number_counts.pop(rid, None)


def run_quality(config: KeywordConfig | None = None, settings: QualitySettings | None = None,
                summarize_settings: SummarizeSettings | None = None, *, engine=None,
                run_id: str | None = None, echo=None, only_ids: Collection[int] | None = None) -> QualitySummary:
    """Re-check every summarized report. only_ids (an upload, s20): write results for these reports only; near
    duplicates are still found against all reports in play, but no other report is changed (the weekly run does)."""
    engine = init_db(engine or get_engine())
    only = None if only_ids is None else set(only_ids)
    config = config or load_keyword_config()
    settings = settings or load_quality_settings()
    summarize_settings = summarize_settings or load_summarize_settings()
    echo = echo or (lambda *_: None)
    s = QualitySummary(run_id=run_id or new_run_id())
    aliases = competitor_aliases(config, summarize_settings.extra_competitors)
    logs: list[tuple[Report, str]] = []

    with Session(engine) as session, session.begin():
        query = select(Report).where(Report.status == STATUS_SUMMARIZED).order_by(Report.id)
        if only is not None:
            query = query.where(Report.id.in_(only))
        summarized = list(session.scalars(query))
        for r in summarized:
            notes = []
            # 1. number check with current rules
            # the same text the summary was written from (the saved PDF's text for a report_pdf summary)
            prepared = saved_summary_input(r, summarize_settings.max_input_chars)
            if prepared and r.cited_numbers is not None:
                source = f"{r.title or ''}\n{prepared[1]}"
                problems = check_numbers(_stored_output(r), source) + _format_problems(r)
                problems += _kept_notes(r, problems)
                new_check = CHECK_NEEDS_REVIEW if problems else CHECK_OK
                if new_check != r.summary_check:
                    s.rechecked.append((r.id, r.summary_check or "-", new_check))
                    notes.append(f"number check {r.summary_check} -> {new_check}")
                r.summary_check = new_check
                r.summary_check_note = "；".join(problems) or None
            # 2. key numbers
            keys = select_key_numbers(json.loads(r.cited_numbers or "[]"))
            r.key_numbers = json.dumps(keys, ensure_ascii=False)
            s.key_number_counts[r.id] = len(keys)
            # 3. category (competitor subject first)
            competitor = competitor_for(summary_subject_texts(r.title, r.summary), aliases)
            cat = sharepoint_category(main_topic_id(r), config, summarize_settings, competitor)
            # a report whose PDF the client uploaded stays filed where it was (FG-11), as the upload process keeps it
            if not (r.pdf_source == PDF_SOURCE_UPLOAD and r.category is not None):
                if cat.subfolder != r.category:
                    s.recategorized.append((r.id, r.category or "-", cat.subfolder or "-"))
                    notes.append(f"category {r.category} -> {cat.subfolder}")
                r.library, r.category, r.subcategory, r.category_note = (
                    INTERNAL_LIBRARY if r.internal_only else cat.library, cat.subfolder,
                    cat.subcategory, cat.note)
            # 4. 內容不足
            snippet_only = r.summary_basis == BASIS_SNIPPET_ONLY
            short = len((r.snippet or "").strip()) < settings.insufficient_snippet_chars
            r.content_insufficient = bool(snippet_only and not keys and short)
            if r.content_insufficient:
                s.insufficient.append(r.id)
            if notes:
                logs.append((r, " | ".join(notes)))
        with session.no_autoflush:
            _drop_rewritten(session, summarized, s, logs)

        # 4b. 內容不足 before a summary exists (sampled summary runs skip these):
        # snippet only and a short snippet. Recomputed with key numbers once summarized.
        waiting = list(session.scalars(select(Report).where(Report.status == "new",
                                                            Report.relevance_level.in_(NEWSLETTER_LEVELS),
                                                            Report.summary.is_(None))))
        if only is not None:
            waiting = [r for r in waiting if r.id in only]
        for r in waiting:
            snippet_only = r.filter_basis == BASIS_SNIPPET_ONLY
            short = len((r.snippet or "").strip()) < settings.insufficient_snippet_chars
            flag = bool(snippet_only and short and report_pdf_text(r) is None)    # a saved PDF is content enough
            if flag != bool(r.content_insufficient):
                logs.append((r, f"content_insufficient {bool(r.content_insufficient)} -> {flag} (before summary)"))
            r.content_insufficient = flag
            if flag:
                s.insufficient.append(r.id)

        # 5. near duplicates among reports still in play
        in_play = list(session.scalars(
            select(Report).where(Report.status.in_(("new", STATUS_SUMMARIZED)),
                                 Report.relevance_level.in_(("高", "中", "低"))).order_by(Report.id)))
        s.duplicates = find_duplicates(in_play, settings, set(adopted_report_ids(session)))
        if only is not None:
            s.duplicates = {k: v for k, v in s.duplicates.items() if k in only}
        for r in in_play:
            if only is not None and r.id not in only:
                continue
            dup = s.duplicates.get(r.id)
            new_of, new_reason = (dup[0], dup[1]) if dup else (None, None)
            if r.duplicate_of != new_of:
                logs.append((r, f"duplicate_of {r.duplicate_of or '-'} -> {new_of or '-'}"
                                + (f" ({new_reason})" if new_reason else "")))
            r.duplicate_of, r.duplicate_reason = new_of, new_reason
        log_rows = [(r.id, r.keyword_id, r.source_domain, note) for r, note in logs]
        total = len(summarized)

    for report_id, keyword_id, domain, note in log_rows:
        log_activity(STEP, run_id=s.run_id, keyword_id=keyword_id, source=domain, result_count=1,
                     reason=f"report_id={report_id} | {note}", engine=engine)
        echo(f"  #{report_id} {note}")
    log_activity(STEP_RUN, run_id=s.run_id, result_count=total,
                 reason=(f"rechecked={len(s.rechecked)} recategorized={len(s.recategorized)} "
                         f"duplicates={len(s.duplicates)} insufficient={len(s.insufficient)}"),
                 reason_code="activity.quality_run",
                 reason_params={"rechecked": len(s.rechecked), "recategorized": len(s.recategorized),
                                "duplicates": len(s.duplicates), "insufficient": len(s.insufficient)},
                 engine=engine)
    return s


def print_quality(s: QualitySummary) -> None:
    print(f"\nrun_id：{s.run_id}")
    print(f"數字檢查結果改變：{len(s.rechecked)} 篇" + "".join(f"\n  #{i} {a} → {b}" for i, a, b in s.rechecked))
    print(f"分類改變：{len(s.recategorized)} 篇" + "".join(f"\n  #{i} {a} → {b}" for i, a, b in s.recategorized))
    print(f"近似重複：{len(s.duplicates)} 篇"
          + "".join(f"\n  #{i} duplicate_of=#{k}（{why}）" for i, (k, why) in sorted(s.duplicates.items())))
    print(f"內容不足：{len(s.insufficient)} 篇" + (f"：{', '.join(f'#{i}' for i in s.insufficient)}"
                                               if s.insufficient else ""))


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    argparse.ArgumentParser(prog="python -m mir quality",
                            description="程式品質檢查：數字重查、關鍵數據、競爭者分類、近似重複、內容不足（不花錢）"
                            ).parse_args(argv)
    s = run_quality(echo=print)
    print_quality(s)
    return 0
