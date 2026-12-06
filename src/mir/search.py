"""Search step: Tavily queries built from the keyword workbook.

For each topic:
1. Build queries with the 查詢組合規則 sheet (keyword + modifiers for the
   topic's category; events also get current and next year). Technology
   queries always get industrial modifiers (config/search.toml) and report
   terms from the 報告型態 rule: English terms for English queries, Chinese
   terms (e.g. 標竿報告) for Chinese queries.
2. Call Tavily with start_date = today - N months (日期 rule, default 12;
   events use 2N to keep the previous edition) and exclude_domains from
   config/search.toml.
3. Drop results from excluded domains and results older than the window
   (when Tavily returns a date).
4. Normalize URLs and drop duplicates (within this run and already in the DB).
5. Save the rest to `reports` with status "new".
6. Technology only: if the topic has fewer usable results than
   min_results_before_fallback, run its report-term queries again without
   report terms (logged as step "search_fallback").

Product pages are not removed here; the Haiku filter marks them low relevance.

Every query writes one activity_log row (step "search_query"); the run ends
with one "search_run" row. A failed query is logged and the run continues;
key/quota errors stop the run because every later query would fail too.

Run: python -m mir.search                 (3 P1 topics from different categories)
     python -m mir.search --ids MT-01,CP-01
     python -m mir.search --mark-excluded  (mark saved reports from excluded domains; no search)
"""

from __future__ import annotations

import argparse
import os
import re
import sys
from dataclasses import dataclass, field
from datetime import date, datetime
from email.utils import parsedate_to_datetime
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from dotenv import load_dotenv
from sqlalchemy import select
from sqlalchemy.orm import Session

from mir.db import (PROJECT_ROOT, STATUS_EXCLUDED, Report, get_engine, init_db, log_activity,
                    new_run_id)
from mir.keywords import KeywordConfig, Topic, load_keyword_config
from mir.settings import SearchSettings, SettingsError, load_search_settings

SOURCE = "tavily"
MAX_QUERY_CHARS = 400          # Tavily rejects longer queries
DEFAULT_MAX_RESULTS = 10
DEFAULT_EN_KEYWORDS = 2        # English keyword variants per topic
DEFAULT_ZH_KEYWORDS = 1        # Chinese keyword variants per topic
EVENT_CATEGORY = "Industry Event"
TECH_CATEGORY = "Technology"

# Query parameters that only track clicks; removing them does not change the page.
TRACKING_PARAMS = {
    "gclid", "fbclid", "msclkid", "mc_cid", "mc_eid", "igshid", "yclid",
    "_hsenc", "_hsmi", "mkt_tok", "ref", "ref_src", "cmpid", "spm",
}


class SearchError(RuntimeError):
    """Search cannot continue (bad key, quota used up). Already logged."""


# ---------- URL normalization ----------

def normalize_url(url: str) -> str:
    """Canonical form used for de-duplication.

    https, lowercase host without www., default port removed, tracking
    parameters removed, remaining parameters sorted, fragment removed,
    trailing slash removed (except root).
    """
    parts = urlsplit(url.strip())
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise ValueError(f"不是有效的網址：{url!r}")
    host = parts.hostname.lower()
    if host.startswith("www."):
        host = host[4:]
    if parts.port and parts.port not in (80, 443):
        host = f"{host}:{parts.port}"
    query = sorted(
        (k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True)
        if not k.lower().startswith("utm_") and k.lower() not in TRACKING_PARAMS
    )
    path = re.sub(r"/{2,}", "/", parts.path) or "/"
    if len(path) > 1:
        path = path.rstrip("/")
    return urlunsplit(("https", host, path, urlencode(query), ""))


def domain_of(normalized_url: str) -> str:
    return urlsplit(normalized_url).hostname or ""


# ---------- query building ----------

@dataclass(frozen=True)
class Query:
    text: str
    fallback: str | None = None   # same query without report terms (Technology only)


def _group(terms: list[str]) -> str:
    quoted = [f'"{t}"' if " " in t else t for t in terms]
    return "(" + " OR ".join(quoted) + ")"


def _compose(keyword: str, modifiers: tuple[str, ...], suffix: str = "",
             report_terms: tuple[str, ...] = ()) -> str:
    """'"keyword" (m1 OR m2) ("report 1" OR ...) suffix', trimming terms until it fits.

    Report terms are dropped first, then modifiers, from the end of each list.
    """
    mods, reports = list(modifiers), list(report_terms)
    while True:
        parts = [f'"{keyword}"']
        if mods:
            parts.append(_group(mods))
        if reports:
            parts.append(_group(reports))
        if suffix:
            parts.append(suffix)
        query = " ".join(parts)
        if len(query) <= MAX_QUERY_CHARS or not (mods or reports):
            return query[:MAX_QUERY_CHARS]
        (reports or mods).pop()


def build_queries(topic: Topic, config: KeywordConfig, today: date, settings: SearchSettings,
                  en_keywords: int = DEFAULT_EN_KEYWORDS,
                  zh_keywords: int = DEFAULT_ZH_KEYWORDS) -> list[Query]:
    en_mods, zh_mods = config.modifiers_for(topic)
    suffix = ""
    if topic.category == EVENT_CATEGORY:  # 產業展會: 年份(當年與次年)
        suffix = f"({today.year} OR {today.year + 1})"

    is_tech = topic.category == TECH_CATEGORY
    en_reports, zh_reports = config.report_terms() if is_tech else ((), ())
    if is_tech:
        en_mods = settings.industrial_modifiers

    def make(kw: str, mods: tuple[str, ...], reports: tuple[str, ...]) -> Query:
        # 技術 + 報告型態: report terms with a fallback query without them.
        if reports:
            return Query(_compose(kw, mods, suffix, reports), fallback=_compose(kw, mods, suffix))
        return Query(_compose(kw, mods, suffix))

    queries = [make(kw, en_mods, en_reports) for kw in topic.keywords_en[:en_keywords]]
    queries += [make(kw, zh_mods, zh_reports) for kw in topic.keywords_zh[:zh_keywords]]
    return list(dict.fromkeys(queries))  # drop exact repeats, keep order


def window_months(topic: Topic, config: KeywordConfig) -> int:
    months = config.date_window_months()
    # 日期 rule: events keep the current and the previous edition.
    return months * 2 if topic.category == EVENT_CATEGORY else months


def months_ago(today: date, months: int) -> date:
    y, m = divmod(today.year * 12 + today.month - 1 - months, 12)
    m += 1
    last_day = [31, 29 if y % 4 == 0 and (y % 100 or y % 400 == 0) else 28,
                31, 30, 31, 30, 31, 31, 30, 31, 30, 31][m - 1]
    return date(y, m, min(today.day, last_day))


def parse_published(value: Any) -> date | None:
    """Tavily returns RFC 2822 or ISO dates, or nothing."""
    if not value:
        return None
    text = str(value).strip()
    try:
        return parsedate_to_datetime(text).date()
    except (TypeError, ValueError, IndexError):
        pass
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00")).date()
    except ValueError:
        return None


# ---------- topic selection ----------

def pick_topics(config: KeywordConfig, ids: list[str] | None = None,
                priority: str = "P1", limit: int = 3) -> list[Topic]:
    """Explicit IDs, or the first topic of `priority` from each category in sheet order."""
    if ids:
        by_id = {t.id: t for t in config.topics}
        missing = [i for i in ids if i not in by_id]
        if missing:
            raise ValueError(f"找不到啟用中的主題：{missing}")
        return [by_id[i] for i in ids]
    picked, seen = [], set()
    for t in config.topics_by_priority(priority):
        if t.category not in seen:
            picked.append(t)
            seen.add(t.category)
        if len(picked) == limit:
            break
    return picked


# ---------- run ----------

@dataclass
class SearchSummary:
    run_id: str
    queries: int = 0
    failed_queries: int = 0
    returned: int = 0
    saved: int = 0
    too_old: int = 0
    duplicate_in_run: int = 0
    already_in_db: int = 0
    invalid_url: int = 0
    excluded_domain: int = 0
    fallback_topics: list[str] = field(default_factory=list)
    stopped_at_query_limit: bool = False   # max_queries reached; later queries were not sent
    skipped_topics: list[str] = field(default_factory=list)
    saved_report_ids: list[int] = field(default_factory=list)


def get_tavily_client():
    from tavily import TavilyClient
    load_dotenv(PROJECT_ROOT / ".env")
    key = os.getenv("TAVILY_API_KEY")
    if not key:
        raise SearchError("找不到 TAVILY_API_KEY，請在 .env 填入")
    return TavilyClient(api_key=key)


def _is_fatal(exc: Exception) -> bool:
    return type(exc).__name__ in {"InvalidAPIKeyError", "MissingAPIKeyError",
                                  "UsageLimitExceededError"}


def run_search(topics: list[Topic], config: KeywordConfig, *, client=None, engine=None,
               settings: SearchSettings | None = None, today: date | None = None,
               run_id: str | None = None, max_results: int = DEFAULT_MAX_RESULTS,
               max_queries: int | None = None, echo=None) -> SearchSummary:
    """max_queries: Tavily searches allowed in this run (None = no limit). Reaching it is logged."""
    today = today or date.today()
    engine = init_db(engine or get_engine())
    summary = SearchSummary(run_id=run_id or new_run_id())
    echo = echo or (lambda *_: None)
    seen_urls: set[str] = set()

    try:
        settings = settings or load_search_settings()
        client = client or get_tavily_client()
    except (SearchError, SettingsError) as exc:
        log_activity("search_run", run_id=summary.run_id, source=SOURCE, error=str(exc), engine=engine)
        raise SearchError(str(exc)) from exc

    def run_query(topic: Topic, query: str, cutoff: date, label: str = "") -> set[str] | None:
        """Run one query, save new reports, log it. Returns usable URLs, or None if it failed."""
        summary.queries += 1
        try:
            response = client.search(
                query=query, search_depth="basic", topic="general",
                start_date=cutoff.isoformat(), max_results=max_results,
                exclude_domains=list(settings.exclude_domains) or None,
                include_usage=True,
            )
        except Exception as exc:  # noqa: BLE001 - every failure is logged
            summary.failed_queries += 1
            log_activity("search_query", run_id=summary.run_id, keyword_id=topic.id,
                         source=SOURCE, reason=f"{label}query: {query}", error=exc, engine=engine)
            echo(f"  [失敗] {topic.id} {query} -> {type(exc).__name__}")
            if _is_fatal(exc):
                log_activity("search_run", run_id=summary.run_id, source=SOURCE,
                             result_count=summary.returned, kept_count=summary.saved,
                             error=f"stopped: {type(exc).__name__}", engine=engine)
                raise SearchError(f"Tavily 無法使用：{type(exc).__name__}") from exc
            return None

        results = response.get("results") or []
        counts = {"excluded": 0, "too_old": 0, "dup_run": 0, "in_db": 0, "bad_url": 0}
        usable: set[str] = set()
        candidates: dict[str, dict[str, Any]] = {}
        for item in results:
            try:
                url = normalize_url(item.get("url", ""))
            except ValueError:
                counts["bad_url"] += 1
                continue
            if settings.is_excluded(domain_of(url)):
                counts["excluded"] += 1
                continue
            published = parse_published(item.get("published_date"))
            if published and published < cutoff:
                counts["too_old"] += 1
                continue
            usable.add(url)
            if url in seen_urls or url in candidates:
                counts["dup_run"] += 1
                continue
            candidates[url] = {**item, "_published": published}

        with Session(engine) as session, session.begin():
            existing = set(session.scalars(
                select(Report.url).where(Report.url.in_(list(candidates)))
            )) if candidates else set()
            new_reports = []
            for url, item in candidates.items():
                seen_urls.add(url)
                if url in existing:
                    counts["in_db"] += 1
                    continue
                new_reports.append(Report(
                    url=url, title=(item.get("title") or "").strip() or None,
                    snippet=item.get("content"), published_at=item["_published"],
                    source_domain=domain_of(url), source_type=SOURCE,
                    keyword_id=topic.id, status="new", run_id=summary.run_id,
                ))
            session.add_all(new_reports)
            session.flush()
            summary.saved_report_ids += [r.id for r in new_reports]

        saved = len(new_reports)
        summary.returned += len(results)
        summary.saved += saved
        summary.excluded_domain += counts["excluded"]
        summary.too_old += counts["too_old"]
        summary.duplicate_in_run += counts["dup_run"]
        summary.already_in_db += counts["in_db"]
        summary.invalid_url += counts["bad_url"]

        dropped = ", ".join(f"{k}={v}" for k, v in counts.items() if v) or "none"
        credits = (response.get("usage") or {}).get("credits")
        reason = f"{label}query: {query} | since {cutoff} | dropped: {dropped}"
        if credits is not None:
            reason += f" | tavily credits: {credits}"
        log_activity("search_query", run_id=summary.run_id, keyword_id=topic.id,
                     source=SOURCE, result_count=len(results), kept_count=saved,
                     reason=reason, engine=engine)
        echo(f"  {topic.id} {label}找到 {len(results):>2}、新增 {saved:>2}（丟掉：{dropped}）  {query}")
        return usable

    def at_limit() -> bool:
        if max_queries is not None and summary.queries >= max_queries:
            summary.stopped_at_query_limit = True
            return True
        return False

    for topic in topics:
        if at_limit():
            summary.skipped_topics.append(topic.id)
            continue
        cutoff = months_ago(today, window_months(topic, config))
        queries = build_queries(topic, config, today, settings)
        topic_urls: set[str] = set()
        for q in queries:
            if at_limit():
                break
            topic_urls |= run_query(topic, q.text, cutoff) or set()

        # Technology fallback: too few results with report terms -> retry without them.
        fallbacks = [q.fallback for q in queries if q.fallback]
        threshold = settings.min_results_before_fallback
        if fallbacks and len(topic_urls) < threshold:
            summary.fallback_topics.append(topic.id)
            log_activity("search_fallback", run_id=summary.run_id, keyword_id=topic.id,
                         source=SOURCE, result_count=len(topic_urls),
                         reason=(f"{len(topic_urls)} usable results with report terms "
                                 f"(< {threshold}); retrying {len(fallbacks)} queries "
                                 f"without report terms"),
                         engine=engine)
            echo(f"  {topic.id} 加報告詞只有 {len(topic_urls)} 篇（< {threshold}），改用不加報告詞的查詢重搜")
            for fb in fallbacks:
                if at_limit():
                    break
                topic_urls |= run_query(topic, fb, cutoff, label="[fallback] ") or set()

    log_activity(
        "search_run", run_id=summary.run_id, source=SOURCE,
        result_count=summary.returned, kept_count=summary.saved,
        reason=(f"topics={','.join(t.id for t in topics)} queries={summary.queries} "
                f"failed={summary.failed_queries} excluded_domain={summary.excluded_domain} "
                f"too_old={summary.too_old} dup_in_run={summary.duplicate_in_run} "
                f"already_in_db={summary.already_in_db} invalid_url={summary.invalid_url} "
                f"fallback_topics={','.join(summary.fallback_topics) or 'none'}"
                + (f" | query limit {max_queries} reached; topics not searched: "
                   f"{','.join(summary.skipped_topics) or 'none'}" if summary.stopped_at_query_limit else "")),
        error=("; ".join(x for x in (
            f"{summary.failed_queries} queries failed" if summary.failed_queries else "",
            f"query limit {max_queries} reached" if summary.stopped_at_query_limit else "") if x) or None),
        reason_code="activity.search_run",
        reason_params={"topics": ",".join(t.id for t in topics), "queries": summary.queries,
                       "failed": summary.failed_queries, "excluded_domain": summary.excluded_domain,
                       "too_old": summary.too_old, "dup_in_run": summary.duplicate_in_run,
                       "already_in_db": summary.already_in_db, "invalid_url": summary.invalid_url,
                       "fallback_topics": ",".join(summary.fallback_topics),
                       **({"query_limit": max_queries, "skipped_topics": ",".join(summary.skipped_topics)}
                          if summary.stopped_at_query_limit else {})},
        engine=engine,
    )
    return summary


EXCLUDED_DOMAIN_REASON = "社群網站，依設定排除"


def exclude_existing_reports(settings: SearchSettings | None = None, *, engine=None,
                             run_id: str | None = None,
                             reason: str = EXCLUDED_DOMAIN_REASON) -> list[int]:
    """Mark already-saved reports from excluded domains as "excluded" (rows are kept).

    New searches drop these domains before saving; this handles rows saved
    before a domain was added to exclude_domains. Safe to run again.
    """
    engine = init_db(engine or get_engine())
    settings = settings or load_search_settings()
    run_id = run_id or new_run_id()
    with Session(engine) as session, session.begin():
        rows = [r for r in session.scalars(select(Report).where(Report.status != STATUS_EXCLUDED))
                if settings.is_excluded(r.source_domain or domain_of(r.url))]
        for r in rows:
            r.status = STATUS_EXCLUDED
            r.status_reason = reason
        ids = [r.id for r in rows]
        domains = sorted({r.source_domain or "" for r in rows})
    log_activity("exclude_existing", run_id=run_id, source="config/search.toml",
                 result_count=len(ids), kept_count=0,
                 reason=f"{reason} | report ids: {ids or 'none'} | domains: {', '.join(domains) or 'none'}",
                 engine=engine)
    return ids


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="Tavily search for keyword topics")
    parser.add_argument("--ids", help="comma-separated topic IDs, e.g. MT-01,CP-01")
    parser.add_argument("--priority", default="P1")
    parser.add_argument("--limit", type=int, default=3)
    parser.add_argument("--max-results", type=int, default=DEFAULT_MAX_RESULTS)
    parser.add_argument("--mark-excluded", action="store_true",
                        help="mark saved reports from excluded domains as excluded, then exit")
    args = parser.parse_args(argv)

    if args.mark_excluded:
        ids = exclude_existing_reports()
        print(f"標示為已排除：{len(ids)} 筆（{EXCLUDED_DOMAIN_REASON}）")
        return 0

    config = load_keyword_config()
    ids = [i.strip() for i in args.ids.split(",")] if args.ids else None
    try:
        topics = pick_topics(config, ids, args.priority, args.limit)
    except ValueError as exc:
        print(f"錯誤：{exc}", file=sys.stderr)
        return 1
    print("主題：" + "、".join(f"{t.id} {t.topic_zh}（{t.category}）" for t in topics))

    try:
        s = run_search(topics, config, max_results=args.max_results, echo=print)
    except SearchError as exc:
        print(f"停止：{exc}（已寫入 activity_log）", file=sys.stderr)
        return 1
    print(f"\nrun_id：{s.run_id}")
    print(f"查詢 {s.queries} 次（失敗 {s.failed_queries}），找到 {s.returned} 筆，新增 {s.saved} 筆")
    print(f"丟掉：排除網域 {s.excluded_domain}、超過日期 {s.too_old}、本次重複 {s.duplicate_in_run}、"
          f"資料庫已有 {s.already_in_db}、網址無效 {s.invalid_url}")
    if s.fallback_topics:
        print(f"改用不加報告詞重搜的主題：{', '.join(s.fallback_topics)}")
    return 1 if s.failed_queries else 0


if __name__ == "__main__":
    raise SystemExit(main())
