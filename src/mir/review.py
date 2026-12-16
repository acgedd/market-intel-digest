"""Write output/review_stage1.md: every summarized report in one file for a person to check.

Per report: title, source link, relevance, basis (full text / snippet only),
summary and key points, cited numbers with their quotes, SharePoint category,
readers with reasons, and the number-check result.

At the end: a spot check. A few random full-text summaries are picked, and
for every cited number the code finds the quote in the stored full text and
prints its character position and the text around it. Nothing is sent to an
AI; this costs nothing. output/ is in .gitignore (it holds report content).

Run: python -m mir review                  (3 random full-text reports in the spot check)
     python -m mir review --sample 5 --seed 42
     python -m mir review --manual           (output/manual_spotcheck.md, checklist for a person)
     python -m mir review --ev               (output/ev_inventory.md, every event-topic report)
"""

from __future__ import annotations

import argparse
import json
from collections import Counter
import random
import re
import sys
import unicodedata
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from mir.db import (BASIS_FULL_TEXT, BASIS_REPORT_PDF, BASIS_SNIPPET_ONLY, CHECK_NEEDS_REVIEW, CHECK_OK, PROJECT_ROOT,
                    STATUS_SUMMARIZED, Report, get_engine, init_db, log_activity)
from mir.keywords import KeywordConfig, load_keyword_config
from mir.quality import newsletter_eligible
from mir.summarize import (READERS, SNIPPET_LABEL, _normalize, _token_pattern, data_numbers_in,
                           listed_readers, main_topic_id, months_to_numbers, numbers_in)

OUTPUT_PATH = PROJECT_ROOT / "output" / "review_stage1.md"
RELEVANCE_ORDER = {"高": 0, "中": 1, "低": 2, "無關": 3}
BASIS_LABEL = {BASIS_FULL_TEXT: "全文", BASIS_SNIPPET_ONLY: "只有摘要（搜尋摘要）",
               BASIS_REPORT_PDF: "完整報告 PDF 全文"}
CHECK_LABEL = {CHECK_OK: "通過", CHECK_NEEDS_REVIEW: "需人工確認"}
CONTEXT_CHARS = 60
_QUOTES = str.maketrans({"‘": "'", "’": "'", "“": '"', "”": '"'})


def _json(value: str | None) -> list:
    return json.loads(value) if value else []


def _md(text: str | None) -> str:
    """One line, safe inside a Markdown table cell."""
    return " ".join((text or "").split()).replace("|", "\\|")


def summarized_reports(session: Session) -> list[Report]:
    rows = list(session.scalars(select(Report).where(Report.status == STATUS_SUMMARIZED)))
    return sorted(rows, key=lambda r: (RELEVANCE_ORDER.get(r.relevance_level, 9), r.id))


def topic_stats(session: Session, reports: list[Report], config: KeywordConfig | None) -> list[str]:
    """Reports per topic ID (search topic, and summarized by main topic), plus topics with none."""
    found = Counter(k for k in session.scalars(select(Report.keyword_id)) if k)
    summarized = Counter(main_topic_id(r) for r in reports)
    eligible = Counter(main_topic_id(r) for r in reports if newsletter_eligible(r))
    topic_ids = [t.id for t in config.topics] if config else []
    ids = topic_ids + sorted((set(found) | set(summarized)) - set(topic_ids), key=str)
    lines = ["## 各主題篇數", "", "| 主題 ID | 主題 | 搜尋到 | 已摘要 | 電子報可用 |", "|---|---|---|---|---|"]
    names = {t.id: t.topic_zh for t in config.topics} if config else {}
    for tid in ids:
        if found[tid] or summarized[tid]:
            lines.append(f"| {tid} | {_md(names.get(tid, '-'))} | {found[tid]} | {summarized[tid]} | {eligible[tid]} |")
    zero = [tid for tid in topic_ids if not summarized[tid]]
    lines += ["", f"**沒有已摘要報告的主題：{len(zero)} 個**（共 {len(topic_ids)} 個啟用主題）", "",
              "、".join(f"{tid} {names[tid]}" for tid in zero) or "（無）", "", "---", ""]
    return lines


def search_topic_stats(session: Session, config: KeywordConfig | None) -> list[str]:
    """Per P1 search topic: reports found, 高, 中, summarized, 待摘要; then P1 topics with no 高."""
    rows = list(session.scalars(select(Report).where(Report.keyword_id.is_not(None))))
    p1 = [t for t in config.topics if t.priority == "P1"] if config else []
    if not p1:
        return []
    stats = {t.id: Counter() for t in p1}
    for r in rows:
        c = stats.get(r.keyword_id)
        if c is None:
            continue
        c["found"] += 1
        c[r.relevance_level or "-"] += 1
        c["summarized"] += r.status == STATUS_SUMMARIZED
        c["pending"] += bool(r.summary_pending)
    total_pending = Counter(r.relevance_level for r in rows if r.summary_pending)
    lines = ["## 各 P1 搜尋主題（依搜尋時的主題）", "",
             "| 主題 ID | 主題 | 搜尋到 | 高 | 中 | 已摘要 | 待摘要 |", "|---|---|---|---|---|---|---|"]
    lines += [f"| {t.id} | {_md(t.topic_zh)} | {stats[t.id]['found']} | {stats[t.id]['高']} | {stats[t.id]['中']} | "
              f"{stats[t.id]['summarized']} | {stats[t.id]['pending']} |" for t in p1]
    no_high = [t for t in p1 if not stats[t.id]["高"]]
    lines += ["", f"待摘要：高 {total_pending['高']} 篇、中 {total_pending['中']} 篇。", "",
              f"**「高」是 0 篇的 P1 主題：{len(no_high)} 個**", "",
              "、".join(f"{t.id} {t.topic_zh}" for t in no_high) or "（無）", "", "---", ""]
    return lines


def reader_stats(reports: list[Report]) -> list[str]:
    """Primary reader per newsletter-ready report, and how often each reader got 1 / 2 / 3."""
    usable = [r for r in reports if newsletter_eligible(r)]
    primary = Counter(r.primary_reader for r in usable if r.primary_reader)
    no_primary = sum(1 for r in usable if not r.primary_reader)
    scores = {name: Counter() for name in READERS}
    for r in usable:
        for x in _json(r.readers):
            if "score" in x and x.get("reader") in scores:
                scores[x["reader"]][x["score"]] += 1
    lines = ["## 主要讀者分布（電子報可用的報告）", "", "| 讀者 | 主要讀者 | 3 分 | 2 分 | 1 分 |",
             "|---|---|---|---|---|"]
    lines += [f"| {name} | {primary[name]} | {scores[name][3]} | {scores[name][2]} | {scores[name][1]} |"
              for name in READERS]
    lines += ["", f"共 {len(usable)} 篇；沒有主要讀者（舊版摘要）{no_primary} 篇；"
              f"讀者理由仍有禁用句 {sum(1 for r in usable if r.reader_reason_flag)} 篇。", "", "---", ""]
    return lines


def report_section(r: Report) -> list[str]:
    lines = [f"## #{r.id} {_md(r.title) or '（無標題）'}", ""]
    lines.append(f"- 來源連結：{r.url}")
    lines.append(f"- 發布者／日期：{_md(r.publisher or r.source_domain)}／"
                 f"{r.published_at.isoformat() if r.published_at else '日期不明'}")
    lines.append(f"- 相關度：{r.relevance_level}（{_md(r.relevance_reason)}）")
    lines.append(f"- 依據：{BASIS_LABEL.get(r.summary_basis, r.summary_basis or '-')}")
    check = CHECK_LABEL.get(r.summary_check, r.summary_check or "-")
    lines.append(f"- 數字檢查：{check}" + (f"（{_md(r.summary_check_note)}）" if r.summary_check_note else ""))
    cat = f"{r.library or '-'} / {r.category or '-'}"
    if r.subcategory:
        cat += f"（子題：{_md(r.subcategory)}）"
    if r.category_note:
        cat += f"［{_md(r.category_note)}］"
    lines.append(f"- 分類：{cat}")
    flags = []
    if r.duplicate_of:
        flags.append(f"近似重複，保留 #{r.duplicate_of}（{_md(r.duplicate_reason)}）")
    if r.content_insufficient:
        flags.append("內容不足（只有摘要、沒有關鍵數據、搜尋摘要太短）")
    lines.append(f"- 電子報可用：{'是' if newsletter_eligible(r) else '否'}"
                 + (f"；{'；'.join(flags)}" if flags else ""))
    lines.append(f"- 摘要 prompt：{r.summary_prompt_version or '-'}")
    if r.primary_reader:
        lines.append(f"- 主要讀者：{r.primary_reader}")
    if r.reader_reason_flag:
        lines.append(f"- 讀者理由：{_md(r.reader_reason_flag)}")
    lines += ["", f"**摘要**（{len(r.summary or '')} 字）", "", _md(r.summary), "", "**重點**", ""]
    lines += [f"- {_md(p)}" for p in _json(r.key_points)]
    lines += ["", "**關鍵數據**（電子報只用這一欄）", ""]
    lines += [f"- {k['type']}｜{_md(k['value'])}：「{_md(k['quote'])}」" for k in _json(r.key_numbers)]         or ["- （無）"]
    lines += ["", "**全部引用數字與原句**（數字檢查用）", ""]
    lines += [f"- {_md(c['number'])}：「{_md(c['quote'])}」" for c in _json(r.cited_numbers)] or ["- （無）"]
    lines += ["", "**適合的讀者**", ""]
    readers = _json(r.readers)
    lines += [f"- {x['reader']}" + (f"（{x['score']} 分）" if "score" in x else "") + f"：{_md(x['reason'])}"
              for x in listed_readers(readers)] or ["- （沒有 2 分以上的讀者）"]
    hidden = [x for x in readers if x not in listed_readers(readers)]
    if hidden:
        lines.append("- 未列出（1 分）：" + "；".join(f"{x['reader']}：{_md(x['reason'])}" for x in hidden))
    lines += ["", "---", ""]
    return lines


# ---------- spot check ----------

@dataclass
class Located:
    number: str
    quote: str
    quote_at: int | None      # character position of the quote in the stored full text
    number_at: int | None     # character position of the number in the stored full text
    context: str
    note: str


def _norm_with_map(text: str) -> tuple[str, list[int]]:
    """NFKC, straight quotes, whitespace collapsed; plus the original index of every kept character."""
    out, pos, prev_space = [], [], False
    for i, ch in enumerate(text):
        for c in unicodedata.normalize("NFKC", ch).translate(_QUOTES):
            if c.isspace():
                if prev_space:
                    continue
                c, prev_space = " ", True
            else:
                prev_space = False
            out.append(c)
            pos.append(i)
    return "".join(out), pos


def locate(number: str, quote: str, full_text: str, seen_limit: int) -> Located:
    norm_text, pos = _norm_with_map(full_text)
    norm_quote = " ".join(unicodedata.normalize("NFKC", quote).translate(_QUOTES).split())
    at = norm_text.find(norm_quote) if norm_quote else -1
    if at < 0:
        return Located(number, quote, None, None, "", "引用句在全文中找不到")
    quote_start = pos[at]
    digits = re.findall(r"\d+(?:\.\d+)?", unicodedata.normalize("NFKC", number).replace(",", ""))
    number_at, note = None, ""
    if digits:
        # allow thousands separators in the source: 1250000 matches 1,250,000
        target = r",?".join(re.escape(ch) for ch in digits[0]).replace(r",?\.,?", r"\.")
        m = re.search(r"(?<!\d)(?<!\d[.,])" + target + r"(?!\d)", norm_text[at:at + len(norm_quote)])
        if m:
            number_at = pos[at + m.start()]
        else:
            note = f"數字 {number} 不在引用句裡"
    else:
        note = "引用數字欄位沒有阿拉伯數字"
    anchor = number_at if number_at is not None else quote_start
    context = " ".join(full_text[max(0, anchor - CONTEXT_CHARS):anchor + CONTEXT_CHARS].split())
    if not note:
        note = "找到" + ("" if quote_start < seen_limit else f"（位置超過送給 AI 的前 {seen_limit} 字）")
    return Located(number, quote, quote_start, number_at, context, note)


def spot_check(reports: list[Report], sample: int, seed: int, seen_limit: int) -> list[str]:
    pool = [r for r in reports if r.summary_basis == BASIS_FULL_TEXT and r.extracted_text
            and _json(r.cited_numbers)]
    picked = sorted(random.Random(seed).sample(pool, min(sample, len(pool))), key=lambda r: r.id)
    lines = ["# 抽查：引用數字對回原文位置", "",
             f"從 {len(pool)} 篇有全文且有引用數字的摘要中，隨機抽 {len(picked)} 篇（seed={seed}，"
             "同一個 seed 會抽到同樣的報告）。位置是資料庫存的全文中的第幾個字（從 0 起算）。", ""]
    found = total = 0
    for r in picked:
        lines += [f"## #{r.id} {_md(r.title)}", "", f"- 來源連結：{r.url}",
                  f"- 全文共 {len(r.extracted_text)} 字", "",
                  "| 數字 | 引用句位置 | 數字位置 | 結果 | 原文前後文 |", "|---|---|---|---|---|"]
        for c in _json(r.cited_numbers):
            loc = locate(c["number"], c["quote"], r.extracted_text, seen_limit)
            total += 1
            found += loc.number_at is not None
            lines.append(f"| {_md(loc.number)} | {loc.quote_at if loc.quote_at is not None else '-'} | "
                         f"{loc.number_at if loc.number_at is not None else '-'} | {_md(loc.note)} | "
                         f"…{_md(loc.context)}… |")
        lines.append("")
    lines.append(f"**抽查結果：{total} 個引用數字中，{found} 個在原文找到位置。**")
    return lines


def write_review(path: Path = OUTPUT_PATH, *, sample: int = 3, seed: int | None = None, engine=None,
                 seen_limit: int = 30000, config: KeywordConfig | None = None) -> tuple[Path, int, int]:
    engine = init_db(engine or get_engine())
    seed = seed if seed is not None else random.SystemRandom().randrange(10_000)
    with Session(engine) as session:
        reports = summarized_reports(session)
        counts = {k: sum(1 for r in reports if r.relevance_level == k) for k in RELEVANCE_ORDER}
        snippet = sum(1 for r in reports if r.summary_basis == BASIS_SNIPPET_ONLY)
        review = sum(1 for r in reports if r.summary_check == CHECK_NEEDS_REVIEW)
        lines = ["# 階段 1 摘要檢查", "",
                 f"產生時間：{datetime.now().strftime('%Y-%m-%d %H:%M')}。共 {len(reports)} 篇已摘要"
                 f"（高 {counts['高']}、中 {counts['中']}）；只有摘要 {snippet} 篇；需人工確認 {review} 篇。",
                 f"電子報可用 {sum(1 for r in reports if newsletter_eligible(r))} 篇"
                 f"（排除近似重複 {sum(1 for r in reports if r.duplicate_of)} 篇、"
                 f"內容不足 {sum(1 for r in reports if r.content_insufficient)} 篇、相關度低或無關"
                 f" {sum(1 for r in reports if r.relevance_level not in ('高', '中'))} 篇）。",
                 "", "依相關度（高、中）再依報告編號排序。", "", "---", ""]
        lines += reader_stats(reports)
        lines += search_topic_stats(session, config)
        lines += topic_stats(session, reports, config)
        for r in reports:
            lines += report_section(r)
        lines += spot_check(reports, sample, seed, seen_limit)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    log_activity("review_file", result_count=len(reports),
                 reason=f"wrote {path.name} | spot check seed={seed} sample={sample}", engine=engine)
    return path, len(reports), seed


MANUAL_PATH = PROJECT_ROOT / "output" / "manual_spotcheck.md"
MANUAL_SEED = 20261115


def source_sentence(quote: str, full_text: str) -> str | None:
    """The stored full-text span the quote matches, pasted as it is in the source (None if not found)."""
    norm_text, pos = _norm_with_map(full_text)
    norm_quote = " ".join(unicodedata.normalize("NFKC", quote).translate(_QUOTES).split())
    at = norm_text.find(norm_quote) if norm_quote else -1
    if at < 0:
        return None
    return full_text[pos[at]:pos[at + len(norm_quote) - 1] + 1]


MANUAL_GUIDE = ["## 怎麼檢查", "",
                 "每篇先列出程式檢查數字的所有欄位全文（摘要、重點、各讀者理由）。",
                 "接著是「數字對照」：同一句原文只貼一次，上方列出用到這句的數字；"
                 "每個數字下面是它出現在哪個欄位，以及那個欄位裡含有這個數字的句子（「摘要怎麼說」）。",
                 "原文從資料庫存的全文照貼，沒有翻譯。",
                 "欄位裡所有資料型數字（金額、百分比、年份、數量）都會列出。"
                 "AI 自己沒有列出引用的數字標「AI 沒列出引用」，原文是程式從全文找到的第一個含這個數字的句子；"
                 "全文找不到時會標明，需要人工確認。",
                 "數字整段比對：4-1、62443-4-1、3.1 是一整個編號，不會被當成「1」或「4」。", "",
                 "每個數字看四件事：", "",
                 "1. 數值一樣嗎",
                 "2. 年份或期間對嗎",
                 "3. 指的東西對嗎（市場規模／CAGR／市占／哪個地區或產品）",
                 "4. 單位對嗎（billion／million、美元／歐元、%）", "",
                 "每句原文下面有勾選欄，看完請勾選；有問題請寫在備註。", ""]


def field_texts(r: Report) -> list[tuple[str, str]]:
    """(field label, text) for every field the number check reads: summary, key points, reader reasons."""
    fields = [("摘要", (r.summary or "").removeprefix(SNIPPET_LABEL))]
    fields += [(f"重點 {i}", p) for i, p in enumerate(_json(r.key_points), 1)]
    fields += [(f"{x.get('reader')}理由", x.get("reason", "")) for x in _json(r.readers)]
    return fields


def _sentences(text: str) -> list[str]:
    return [s.strip() for s in re.split(r"(?<=[。！？；])|\n", text) if s and s.strip()]


def _wanted(number: str) -> set[str]:
    return set(numbers_in(months_to_numbers(_normalize(number))))


def _has(text: str, wanted: set[str]) -> bool:
    return bool(wanted) and wanted <= set(numbers_in(months_to_numbers(_normalize(text))))


def number_places(number: str, fields: list[tuple[str, str]]) -> list[tuple[str, str]]:
    """(field label, the sentence of that field holding the number) for each field that has it."""
    wanted = _wanted(number)
    places = []
    for label, text in fields:
        if _has(text, wanted):
            sentence = next((s for s in _sentences(text) if _has(s, wanted)), text)
            places.append((label, sentence))
    return places


# Where a source sentence ends. 。！？； need no space after them (closing quotes and brackets stay
# with their sentence); . ! ? only end one when a space or a new line follows.
_SOURCE_END = re.compile(r"[。！？；｡]+[」』”’）)】》〉\"']*\s*|(?<=[.!?])\s+|\n+")
UNCITED_TAG = "AI 沒列出引用"


def _source_sentences(text: str):
    start = 0
    for m in _SOURCE_END.finditer(text):
        yield text[start:m.end()].strip()
        start = m.end()
    yield text[start:].strip()


def find_source_sentence(number: str, full_text: str, title: str | None = None) -> str | None:
    """First sentence of the title or stored full text holding the number as a whole piece."""
    wanted = _wanted(number)
    for s in _source_sentences(f"{title or ''}\n{full_text or ''}"):
        if s and _has(s, wanted):
            return s
    return None


def uncited_numbers(fields: list[tuple[str, str]], cited: list[dict]) -> list[str]:
    """Data numbers in the checked fields that no cited number covers, as written in the field."""
    covered = set().union(*(_wanted(c["number"]) for c in cited)) if cited else set()
    out: list[str] = []
    for _, text in fields:
        norm = _normalize(text)
        for token in data_numbers_in(text):
            if token in covered:
                continue
            m = _token_pattern(token).search(norm)
            shown = m.group() if m else token
            if shown not in out:
                out.append(shown)
    return out


@dataclass
class ManualSpotcheck:
    path: Path
    ids: list[int]
    field_counts: Counter        # field kind (摘要 / 重點 / 讀者理由) -> numbers found there
    missing: list[tuple[int, str]]   # (report id, number) found in no field
    uncited: list[tuple[int, str]] = None             # (report id, number) the AI did not cite
    uncited_not_found: list[tuple[int, str]] = None   # ... and not found in the stored full text


def _field_kind(label: str) -> str:
    return "重點" if label.startswith("重點") else ("讀者理由" if label.endswith("理由") else label)


def write_manual_spotcheck(path: Path = MANUAL_PATH, *, sample: int = 10, seed: int = MANUAL_SEED,
                           engine=None) -> ManualSpotcheck:
    """Checklist for a person: random summarized full-text reports with every checked field, each cited
    number with the field sentence that uses it, and each source sentence pasted once from the stored
    full text. Tick boxes are left empty; nothing is ticked by the code."""
    engine = init_db(engine or get_engine())
    counts, missing, uncited_all, not_found = Counter(), [], [], []
    with Session(engine) as session:
        pool = sorted((r for r in summarized_reports(session)
                       if r.summary_basis == BASIS_FULL_TEXT and r.extracted_text), key=lambda r: r.id)
        picked = sorted(random.Random(seed).sample(pool, min(sample, len(pool))), key=lambda r: r.id)
        lines = ["# 人工抽查清單", "",
                 f"隨機種子（seed）：{seed}。從 {len(pool)} 篇「已摘要且有全文」的報告中抽 {len(picked)} 篇；"
                 "同一個 seed 會抽到同樣的報告。", ""] + MANUAL_GUIDE + ["---", ""]
        for r in picked:
            fields = field_texts(r)
            lines += [f"## #{r.id} {_md(r.title) or '（無標題）'}", "", f"- 原文連結：{r.url}", "",
                      "### 被檢查的欄位", "", "**摘要**", "", fields[0][1], ""]
            points = [(label, text) for label, text in fields if label.startswith("重點")]
            if points:
                lines += ["**重點**", ""] + [f"{label[3:]}. {text}" for label, text in points] + [""]
            scores = {x.get("reader"): x.get("score") for x in _json(r.readers)}
            reasons = [(label, text) for label, text in fields if label.endswith("理由")]
            if reasons:
                lines += ["**讀者理由**", ""]
                lines += [f"- {label[:-2]}（{scores.get(label[:-2], '-')} 分）：{text}" for label, text in reasons]
                lines += [""]
            lines += ["### 數字對照", ""]
            # group numbers by the source sentence they cite, so each sentence is pasted once
            groups: dict[str, list[dict]] = {}
            cited_list = _json(r.cited_numbers)
            for c in cited_list:
                found = source_sentence(c["quote"], r.extracted_text)
                key = (" ".join(found.split()) if found is not None
                       else f"（在全文中找不到這句。AI 給的引用句：{' '.join(c['quote'].split())}）")
                groups.setdefault(key, []).append(c)
            # data numbers the AI did not cite: the code finds the source sentence itself
            for n in uncited_numbers(fields, cited_list):
                uncited_all.append((r.id, n))
                found = find_source_sentence(n, r.extracted_text, r.title)
                if found is None:
                    not_found.append((r.id, n))
                key = (" ".join(found.split()) if found is not None
                       else "（全文找不到含這個數字的句子，需人工確認）")
                groups.setdefault(key, []).append({"number": n, "uncited": True})
            if not groups:
                lines += ["（這篇沒有資料型數字）", ""]
            for sentence, cited in groups.items():
                tag = f"（{UNCITED_TAG}，程式從全文找到的句子）" if all(c.get("uncited") for c in cited) else ""
                lines += [f"{'、'.join(c['number'] for c in cited)} → 原文{tag}：{sentence}", ""]
                for c in cited:
                    note = f"（{UNCITED_TAG}）" if c.get("uncited") else ""
                    places = number_places(c["number"], fields)
                    if not places:
                        missing.append((r.id, c["number"]))
                        lines.append(f"- {c['number']}：在任何被檢查的欄位都找不到{note}")
                        continue
                    lines.append(f"- {c['number']}：出現在 {'、'.join(label for label, _ in places)}{note}")
                    for label, said in places:
                        counts[_field_kind(label)] += 1
                        lines.append(f"  - 摘要怎麼說（{label}）：{said}")
                lines += ["", "[ ] 正確  [ ] 有問題", ""]
            lines += ["備註：", "", "---", ""]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    log_activity("manual_spotcheck_file", result_count=len(picked),
                 reason=(f"wrote {path.name} | seed={seed} | ids={','.join(str(r.id) for r in picked)}"
                         f" | numbers in no field: {len(missing)} | uncited: {len(uncited_all)}"
                         f" | uncited not in full text: {len(not_found)}"),
                 error=f"{len(missing)} cited numbers in no checked field" if missing else None,
                 engine=engine)
    return ManualSpotcheck(path, [r.id for r in picked], counts, missing, uncited_all, not_found)


EV_PATH = PROJECT_ROOT / "output" / "ev_inventory.md"
EV_PREFIX = "EV-"
EV_LEVELS = ("高", "中", "低", "無關", None)


def _is_event_report(r: Report) -> bool:
    topics = [t for t in (r.topic_ids or "").split(",") if t]
    return (r.keyword_id or "").upper().startswith(EV_PREFIX) or any(t.upper().startswith(EV_PREFIX)
                                                                     for t in topics)


def write_ev_inventory(path: Path = EV_PATH, *, engine=None) -> tuple[Path, Counter]:
    """Every report from an event (EV) topic: title, link, relevance and the reason it got that level.
    Reports never judged (date too old, excluded site, ...) show their status reason. Read only."""
    engine = init_db(engine or get_engine())
    with Session(engine) as session:
        reports = [r for r in session.scalars(select(Report).order_by(Report.id)) if _is_event_report(r)]
        levels = Counter(r.relevance_level for r in reports)
        by_topic: dict[str, Counter] = {}
        for r in reports:
            by_topic.setdefault(r.keyword_id or "-", Counter())[r.relevance_level] += 1
        label = {None: "未篩選"}
        lines = ["# 展會（EV）主題報告盤點", "",
                 f"產生時間：{datetime.now():%Y-%m-%d %H:%M}。只盤點，不改篩選規則。", "",
                 f"共 {len(reports)} 篇：" + "、".join(f"{label.get(lv, lv)} {levels[lv]}" for lv in EV_LEVELS
                                                     if levels[lv]) + "。", "",
                 "## 各主題篇數", "", "| 搜尋主題 | 高 | 中 | 低 | 無關 | 未篩選 |", "|---|---|---|---|---|---|"]
        lines += [f"| {t} | " + " | ".join(str(c[lv]) for lv in EV_LEVELS) + " |" for t, c in sorted(by_topic.items())]
        lines.append("")
        for lv in EV_LEVELS:
            group = [r for r in reports if r.relevance_level == lv]
            if not group:
                continue
            lines += [f"## {label.get(lv, lv)}（{len(group)} 篇）", ""]
            for r in group:
                reason = r.relevance_reason if lv else (r.status_reason or r.filter_error or "-")
                lines += [f"### #{r.id} {_md(r.title) or '（無標題）'}", "",
                          f"- 網址：{r.url}",
                          f"- 搜尋主題：{r.keyword_id or '-'}；篩選主題：{r.topic_ids or '-'}",
                          f"- 相關度：{label.get(lv, lv)}；報告類型：{r.report_type or '-'}；"
                          f"擷取：{r.extract_status or '-'}；狀態：{r.status or '-'}",
                          f"- 判成這個等級的理由：{_md(reason)}",
                          f"- 子資料夾：{r.category or '-'}", ""]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    log_activity("ev_inventory_file", result_count=len(reports),
                 reason=f"wrote {path.name} | " + " ".join(f"{label.get(lv, lv)}={levels[lv]}" for lv in EV_LEVELS),
                 engine=engine)
    return path, levels


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(prog="python -m mir review", description="產生 output/review_stage1.md")
    parser.add_argument("--sample", type=int, help="抽查幾篇（預設 review 3 篇、--manual 10 篇）")
    parser.add_argument("--seed", type=int, help="隨機種子；同一個數字會抽到同樣的報告")
    parser.add_argument("--manual", action="store_true",
                        help=f"改產生 output/manual_spotcheck.md（人工抽查清單，預設 seed {MANUAL_SEED}）")
    parser.add_argument("--ev", action="store_true",
                        help="改產生 output/ev_inventory.md（展會主題報告盤點：標題、網址、相關度、理由）")
    args = parser.parse_args(argv)
    if args.ev:
        path, levels = write_ev_inventory()
        print(f"已寫入 {path}（{sum(levels.values())} 篇："
              + "、".join(f"{lv or '未篩選'} {levels[lv]}" for lv in EV_LEVELS if levels[lv]) + "）")
        return 0
    if args.manual:
        m = write_manual_spotcheck(sample=args.sample or 10,
                                   seed=args.seed if args.seed is not None else MANUAL_SEED)
        print(f"已寫入 {m.path}（{len(m.ids)} 篇：{', '.join(f'#{i}' for i in m.ids)}）")
        print("數字出現的欄位：" + "、".join(f"{k} {v}" for k, v in m.field_counts.items()))
        print(f"{UNCITED_TAG}的數字：{len(m.uncited)} 個" +
              (f"；全文找不到原句 {len(m.uncited_not_found)} 個（需人工確認）：" +
               "、".join(f"#{i} {n}" for i, n in m.uncited_not_found) if m.uncited_not_found else ""))
        if m.missing:
            print("[錯誤] 這些引用數字在任何被檢查的欄位都找不到：" +
                  "、".join(f"#{i} {n}" for i, n in m.missing))
            return 1
        return 0
    path, n, seed = write_review(sample=args.sample or 3, seed=args.seed, config=load_keyword_config())
    print(f"已寫入 {path}（{n} 篇，抽查 seed={seed}）")
    return 0
