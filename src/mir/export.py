"""Zip export of the adopted reports (s21 plan, section 6): one Markdown file per report
and metadata.csv, built in memory. No web framework, nothing written to disk.

What goes in: summary, key points, key numbers (each with the sentence the AI quoted
for it, called a source sentence only if the report passed the number check),
metadata and the original link. Never the full text, the search snippet,
downloaded files or the reader reasons (hard rule 3). Numbers are copied as they
are stored (hard rule 2). Every adopted report goes in; anything the client
should know about it is written as a warning, never dropped silently.

All text from web pages and the AI is untrusted: it never chooses a folder name,
file names are cleaned, Markdown markup is escaped and CSV cells cannot run as
formulas.
"""

from __future__ import annotations

import csv
import io
import json
import re
import unicodedata
import zipfile
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from urllib.parse import urlsplit

from mir.api.timefmt import iso_date, iso_utc
from mir.coded import CodedError
from mir.curation import (FIELD_CATEGORY, FIELD_LIBRARY, INTERNAL_LIBRARY, SUMMARY_SOURCE_LABELS, effective_access,
                          effective_content_type, effective_value, summary_source)
from mir.db import (BASIS_REPORT_PDF, BASIS_SNIPPET_ONLY, CHECK_NEEDS_REVIEW, CHECK_OK, CONTENT_FULL_REPORT,
                    PDF_SOURCE_UPLOAD, STATUS_EXCLUDED, Report, ReportCuration, has_pdf, summary_is_from_saved_pdf)
from mir.settings import LIBRARIES, SHAREPOINT_SUBFOLDERS

UNCLASSIFIED = "未分類"
METADATA_NAME = "metadata.csv"
NO_LINK = "無可用的原文連結"
EARLIER_PDF_LABEL = "前一版 PDF 全文"            # the saved PDF was replaced and the summary is not written again yet
REGISTRATION_NOTE = "註冊取得"                  # full report C: the client registered, got the PDF and uploaded it
UPLOAD_NO_LINK = "內部購買（無公開連結）"      # same words as the detail page and newsletter.UPLOAD_NO_LINK
BAD_DATA = "資料格式錯誤，部分內容無法讀取"
# full report B: the zip never holds a PDF, its text, its file name or a link to it; only this sentence
PDF_KEPT_NOTE = "已保存在系統內（匯出檔不含 PDF；請登入系統，在這篇報告的頁面開啟）"
MAX_REPORTS = 1000
MAX_BYTES = 50 * 1024 * 1024          # all files together, before compression
MAX_NAME_CHARS = 80
MAX_NAME_BYTES = 120                  # macOS allows 255 bytes; Windows limits the whole path to about 260
MAX_QUOTE_CHARS = 600                 # a "sentence" can be a whole table; also used by the report detail
VERIFIED_QUOTE = "原文句子"             # only when the report's summary_check is ok
UNVERIFIED_QUOTE = "AI 引用句（未通過原文核對，使用前請對照原文）"
FORCED_INTERNAL = "強制（僅限內部）"

_RESERVED_NAMES = {"CON", "PRN", "AUX", "NUL"} | {
    f"{device}{n}" for device in ("COM", "LPT") for n in "0123456789¹²³"}
_UNSAFE_IN_NAMES = str.maketrans({c: " " for c in '<>:"/\\|?*'})
_BIDI_CONTROLS = set(map(chr, [*range(0x202A, 0x202F), *range(0x2066, 0x206A)]))
_MARKDOWN_BLOCK_STARTS = "#=-+*~`|"
_NUMBER_GROUP = re.compile(r"\d(?:[\d,.]*\d)?")
# A numeric phrase is a number with everything around it that changes what it means: sign,
# brackets, currency before or after, thousands written with commas, spaces or apostrophes,
# units in English (any case) or Chinese, and ranges. Matched on _folded text, so full-width
# characters are ASCII there. A cut never goes through one (see _safe_cut).
_CURRENCY_ZH = (r"新台幣|新臺幣|新台币|台幣|臺幣|台币|人民幣|人民币|美金|美元|歐元|欧元|日圓|日圆|日元|"
                r"港幣|港币|港元|韓元|韩元|英鎊|英镑")
_CURRENCY_CODE = r"(?:USD|NTD|TWD|EUR|JPY|CNY|RMB|GBP|HKD|KRW|INR|CHF|AUD|CAD|SGD)(?![A-Za-z])"
_BEFORE_NUMBER = (
    r"(?:(?:(?:US|NT|HK|AU|CA|SG) ?\$|[A-Za-z]{0,4}[$€£¥₩₹]"
    r"|(?<![A-Za-z])(?:Rs\.?|" + _CURRENCY_CODE + r")"
    r"|" + _CURRENCY_ZH + r"|百分之|約|约|近|逾|超過|超过|第|[+\-±~(\[]"
    r"|[A-Za-z]{1,20}(?=\d)"                           # attached: v2, IEC62443
    r") ?){0,5}")
_DIGITS = (
    r"(?:(?<![0-9A-Za-z.])\.)?"                        # a leading decimal: .5, $.5
    r"(?:(?<![\d.,])\d{1,3}(?:[ ']\d{3}(?!\d)){1,5}(?:[.,]\d+)*"      # 1 500 000, 1'500'000
    r"|\d(?:[\d,.]*\d)?)")
_AFTER_NUMBER = (
    r"[A-Za-z]{0,20}"                                  # attached: 5G, 10GbE, 2nd, 5M
    r"(?: ?(?:(?:percentage points?|basis points?|per ?cent|percent|pct|bps|ppts?|hundred|thousands?"
    r"|millions?|billions?|trillions?|crores?|lakhs?|mln|mn|bln|bn|tn|dollars?|euros?|yuan|yen|pounds?"
    r"|[kmb])(?![A-Za-z])|" + _CURRENCY_CODE +
    r"|個百分點|个百分点|百分點|百分点|百(?!分之)|[十千萬万億亿兆]|多|餘|余|幾|几"
    r"|" + _CURRENCY_ZH + r"|元|圓|圆|[倍成年月日]|以上|左右|[%‰)\]])"
    r"|(?<=[)\]%])[A-Za-z]{1,20})*")                   # (2.5)x
_JOINER = (r"(?: ?(?:[~〜/:×\-]|至|到|(?<![A-Za-z])(?:to|and|x)(?![A-Za-z])) ?"      # ranges
           r"|(?<=[十百千萬万億亿兆多餘余年月]) ?)")                                    # 1兆2,000, 3月15日
_NUMBER_PHRASE = re.compile(
    _BEFORE_NUMBER + _DIGITS + _AFTER_NUMBER
    + r"(?:" + _JOINER + _BEFORE_NUMBER + _DIGITS + _AFTER_NUMBER + r")*", re.IGNORECASE)
_ENDS_IN_CURRENCY = re.compile(
    r"(?:(?:" + _CURRENCY_CODE + r")|" + _CURRENCY_ZH + r"|[$€£¥₩₹])[ (\[]*$", re.IGNORECASE)
# Safety net for what the rule above does not list: places where a sentence can be cut ...
_ALWAYS_BREAK = set("，。、；：！？（）「」『』【】《》()\n")
_LATIN_BREAK = set(",;:.!?")           # only before a space: not in 1,500 or 3.5
BREAK_SLACK = 40                       # how far a cut looks for such a place
CUT_BUDGET = 80                        # after this, dense numbers (a table) are cut between two of them
_FOLD = str.maketrans({"‘": "'", "’": "'", "“": '"', "”": '"', "*": None, "_": None, "`": None,
                       **{dash: "-" for dash in "‐‑‒–—−"}})

CSV_COLUMNS = ("編號", "檔案路徑", "標題", "原文連結", "來源網域", "發布者", "發布日期", "系統找到時間(UTC)", "文件庫",
               "子資料夾", "分類方式", "系統子題", "主題ID", "相關度", "主要讀者", "讀者分數", "摘要依據", "數字檢查",
               "僅限內部使用", "注意事項", "採用者", "採用時間(UTC)", "來源類型", "授權範圍", "類型", "取得方式")

# Full report A: the effective type and access as the metadata sheet writes them
CONTENT_TYPE_LABELS = {"full_report": "Full Report", "news": "News", "short_article": "Short Article"}
ACCESS_LABELS = {"free": "免費下載", "form_required": "需提供個人資料", "paid": "需付費", "failed": "取得失敗",
                 "unknown": "未確認"}


class ExportError(CodedError, RuntimeError):
    """The export cannot be made. No partial file is returned."""


class ExportTooLarge(ExportError):
    """Over a limit. The message says by how much and is shown to the user."""


@dataclass(frozen=True)
class ExportResult:
    data: bytes
    count: int            # reports in the zip
    flagged: int          # reports with at least one warning


# ---------- names and paths ----------

def _cut_name(name: str) -> str:
    """At most MAX_NAME_CHARS characters and MAX_NAME_BYTES bytes, cut between characters."""
    kept, size = [], 0
    for ch in name[:MAX_NAME_CHARS]:
        size += len(ch.encode("utf-8"))
        if size > MAX_NAME_BYTES:
            break
        kept.append(ch)
    return "".join(kept).strip(". ")


def safe_title(title: str | None) -> str:
    """A title turned into part of a file name that is safe on Windows and macOS."""
    name = unicodedata.normalize("NFC", title or "")
    name = re.sub(r"[\r\n\t]", " ", name)
    name = "".join(ch for ch in name if unicodedata.category(ch)[0] != "C")   # control and hidden characters
    name = " ".join(name.translate(_UNSAFE_IN_NAMES).split())
    name = _cut_name(name.strip(". ")) or "report"
    if name.split(".")[0].rstrip().upper() in _RESERVED_NAMES:
        name = _cut_name("_" + name)
    return name


def safe_filename(report_id: int, title: str | None) -> str:
    """<id>_<title>.md. The id keeps names different even when titles are the same or differ
    only in upper and lower case."""
    return f"{report_id:04d}_{safe_title(title)}.md"


def check_segment(segment: str) -> str:
    """Last check on every part of a path inside the zip."""
    if segment in ("", ".", "..") or any(c in segment for c in "/\\\x00"):
        raise ExportError(f"匯出路徑不安全，已停止：{segment!r}")
    return segment


def folder_names(library: str | None, category: str | None) -> tuple[str, str]:
    """Folder names come only from the fixed lists, never from stored or typed text."""
    return (library if library in LIBRARIES else UNCLASSIFIED,
            category if category in SHAREPOINT_SUBFOLDERS else UNCLASSIFIED)


# ---------- text ----------

def clean(text: str) -> str:
    """Drops what cannot be encoded or can disguise text: control characters other than
    newline and tab, lone surrogates and text direction overrides."""
    return "".join(ch for ch in text
                   if ch in "\n\t" or (ch not in _BIDI_CONTROLS and unicodedata.category(ch) not in ("Cc", "Cs")))


def one_line(value: object) -> str:
    return "" if value is None else clean(" ".join(str(value).split()))


def _entities(text: str) -> str:
    """No HTML tags, links or images can be formed."""
    for old, new in (("&", "&amp;"), ("<", "&lt;"), (">", "&gt;"), ("[", "&#91;"), ("]", "&#93;")):
        text = text.replace(old, new)
    return text


def _no_block_start(line: str) -> str:
    """A backslash stops a line from becoming a heading, list, rule, code fence or table."""
    return "\\" + line if line and line[0] in _MARKDOWN_BLOCK_STARTS else line


def escape_line(value: object) -> str:
    """Untrusted text for a single line of Markdown."""
    return _entities(one_line(value))


def escape_block(value: object) -> str:
    """Untrusted text that keeps its lines (the summary)."""
    lines = "" if value is None else str(value).splitlines()
    return "\n".join(_no_block_start(escape_line(line)) for line in lines).strip()


def safe_url(url: object) -> str | None:
    """Only http and https links with a host. Anything else is not written as a link."""
    if not isinstance(url, str):
        return None
    url = url.strip()
    if any(ch.isspace() or unicodedata.category(ch)[0] == "C" for ch in url):
        return None
    try:
        parts = urlsplit(url)
        host = parts.hostname
    except ValueError:
        return None
    if parts.scheme not in ("http", "https") or not host:
        return None
    for old, new in (("<", "%3C"), (">", "%3E"), ('"', "%22"), ("`", "%60")):
        url = url.replace(old, new)
    return url


def _folded(text: str) -> tuple[str, list[int]]:
    """Text as summarize compares it (NFKC, straight quotes, "-" for dashes, no Markdown bold
    or code marks, single spaces), plus the original index of every kept character. Done one
    character at a time so a position can be mapped back."""
    out: list[str] = []
    positions: list[int] = []
    for index, original in enumerate(text):
        for ch in unicodedata.normalize("NFKC", original).translate(_FOLD):
            if ch.isspace():
                if out and out[-1] == " ":
                    continue
                ch = " "
            out.append(ch)
            positions.append(index)
    return "".join(out), positions


def _find_whole(token: str, text: str) -> list[tuple[int, int]]:
    """Every place `token` is in `text`, never inside a longer number ("5" is not in "1.5" or "2025")."""
    before = r"(?<!\d)(?<!\d[,.])" if token[0].isdigit() else ""
    after = r"(?![,.]?\d)" if token[-1].isdigit() else ""
    return [m.span() for m in re.finditer(before + re.escape(token) + after, text)]


def _find_number(quote: str, value: str) -> tuple[int, int] | None:
    """The part of the original quote (start, end) that must stay in view, or None if unsure.
    Sure means: the whole value is there, or each of its numbers is there exactly once."""
    text, positions = _folded(quote)
    wanted = _folded(value)[0].strip()
    spans: list[tuple[int, int]] = []
    if wanted and not _NUMBER_GROUP.fullmatch(wanted):    # a bare number must pass the stricter test
        spans = _find_whole(wanted, text)[:1]
    if not spans:                                         # the value is not written the same way
        for number in _NUMBER_GROUP.findall(wanted):
            found = _find_whole(number, text)
            if len(found) != 1:
                return None                               # missing, or could be either place
            spans += found
    if not spans:
        return None
    return positions[min(s for s, _ in spans)], positions[max(e for _, e in spans) - 1] + 1


def _past_neighbour(text: str, at: int, step: int) -> int:
    """From the edge of a phrase in folded text, the far edge of the word next to it (step -1:
    before, +1: after): a Latin word, or up to 4 Chinese characters. Stops at punctuation."""
    def char(i: int) -> str:
        index = i if step > 0 else i - 1
        return text[index] if 0 <= index < len(text) else ""

    i = at + step if char(at) == " " else at
    latin = char(i).isascii()
    for _ in range(20 if latin else 4):
        ch = char(i)
        if not ch or ch.isascii() != latin or ch in _ALWAYS_BREAK or ch in _LATIN_BREAK or ch == " ":
            break
        i += step
    return i


def _number_phrases(quote: str) -> tuple[list[tuple[int, int]], list[tuple[int, int]]]:
    """In positions of the original quote: every numeric phrase, and the same phrases each
    stretched over the word before and after it."""
    text, positions = _folded(quote)

    def original(start: int, end: int) -> tuple[int, int]:
        return positions[start], positions[end - 1] + 1

    found: list[tuple[int, int]] = []
    for m in _NUMBER_PHRASE.finditer(text):
        start, end = m.span()
        # "5 USD (3.5)": the currency may belong to either number, so the two stay together
        if found and not text[found[-1][1]:start].strip() and _ENDS_IN_CURRENCY.search(
                text, max(found[-1][0], found[-1][1] - 8), found[-1][1]):
            start = found.pop()[0]
        found.append((start, end))
    phrases: list[tuple[int, int]] = []
    halos: list[tuple[int, int]] = []
    for first, last in found:
        start, end = original(first, last)
        if phrases and start < phrases[-1][1]:         # one character that NFKC split, like ㎡
            start = phrases.pop()[0]
        phrases.append((start, end))
        halos.append(original(_past_neighbour(text, first, -1), _past_neighbour(text, last, 1)))
    return phrases, halos


def _is_break(quote: str, at: int) -> bool:
    """Whether the quote can be cut between at - 1 and at as between two clauses."""
    if not 0 < at < len(quote):
        return False
    before, after = quote[at - 1], quote[at]
    if before in _ALWAYS_BREAK or after in _ALWAYS_BREAK:
        return True
    if before in _LATIN_BREAK and after.isspace():
        return True
    return after in _LATIN_BREAK and (at + 1 == len(quote) or quote[at + 1].isspace())


def _safe_cut(quote: str, cut: int, step: int, limit: int, phrases: list[tuple[int, int]],
              halos: list[tuple[int, int]]) -> int:
    """Where to really cut. step +1 is the left edge, which may only move right; -1 the right
    edge, which may only move left: the window never grows. Neither passes limit (the value).

    A cut inside a numeric phrase or the word next to it moves to the nearest clause break
    within BREAK_SLACK; if there is none, past the phrase and that word. It never ends inside
    a phrase."""
    near = [(s, e) for s, e in halos if s <= cut + 200 and e >= cut - 200]

    def around(at: int) -> list[tuple[int, int]]:
        return [(s, e) for s, e in near if (s <= at < e if step > 0 else s < at <= e)]

    def inside(at: int) -> bool:
        return any(s < at < e for s, e in phrases)

    if not around(cut):
        return cut
    for at in range(cut, cut + step * (BREAK_SLACK + 1), step):
        if (at - limit) * step > 0:
            break
        if _is_break(quote, at) and not inside(at):
            return at
    at = cut
    while around(at) and abs(at - cut) < CUT_BUDGET:
        at = max(e for _, e in around(at)) if step > 0 else min(s for s, _ in around(at))
    for s, e in phrases if step > 0 else reversed(phrases):
        if s < at < e:
            at = e if step > 0 else s
    return min(at, limit) if step > 0 else max(at, limit)


def _widened(span: tuple[int, int], numbers: list[tuple[int, int]]) -> tuple[int, int]:
    """The span stretched so that it holds its numbers whole, with signs and units."""
    first, last = span
    for s, e in numbers:
        if s < last and first < e:
            first, last = min(first, s), max(last, e)
    return first, last


def _first_place(quote: str, value: str) -> tuple[int, int]:
    """The first place that could be the value, else the start of the quote."""
    text, positions = _folded(quote)
    wanted = _folded(value)[0].strip()
    for token in ([wanted] if wanted else []) + _NUMBER_GROUP.findall(wanted):
        found = _find_whole(token, text)
        if found:
            start, end = found[0]
            return positions[start], positions[end - 1] + 1
    return 0, 0


def clip_quote(quote: str, value: str, *, always_cut: bool = False) -> str:
    """At most MAX_QUOTE_CHARS of the quote, keeping the value's numbers in view. A number is
    never shown in part: one that a cut would go through is left out whole, with its unit and
    currency (see _safe_cut). For display only.

    If it is not certain where the value's numbers are, or they do not fit:
    - zip export: the quote (the AI's own) is not cut, cutting could remove the very number it
      supports.
    - report detail (always_cut): the sentence comes from the full text and can be all of it,
      so it is cut anyway, around the first place that could be the value."""
    if len(quote) <= MAX_QUOTE_CHARS:
        return quote
    numbers, halos = _number_phrases(quote)
    span = _find_number(quote, value)
    if span is not None:
        span = _widened(span, numbers)
    if span is None or span[1] - span[0] > MAX_QUOTE_CHARS:
        if not always_cut:
            return quote
        span = _widened(_first_place(quote, value), numbers)
    first, last = span
    if last - first > MAX_QUOTE_CHARS:         # one very long "number": show what comes before it
        last = first
    start = max(0, first - (MAX_QUOTE_CHARS - (last - first)) // 2)
    end = start + MAX_QUOTE_CHARS
    if start > 0:
        start = _safe_cut(quote, start, 1, first, numbers, halos)
    if end < len(quote):
        end = _safe_cut(quote, end, -1, last, numbers, halos)
    if end <= start:                           # one very long "number" filled the whole window
        return "…"
    return ("…" if start else "") + quote[start:end] + ("…" if end < len(quote) else "")


def clip_head(text: str, limit: int) -> str:
    """The first `limit` characters at most, then "…". Like clip_quote it never shows part of a
    number, so it needs the whole text, not an already cut piece. For display only."""
    if len(text) <= limit:
        return text
    numbers, halos = _number_phrases(text)
    return text[:_safe_cut(text, limit, -1, 0, numbers, halos)] + "…"


# ---------- text the AI wrote: one rule for the report detail and the export ----------

# A "number" the AI wrote (cited_numbers number, key_numbers value) is short. A longer one is text
# that the limit on original text does not cover, so it is not shown.
MAX_VALUE_CHARS = 50
# summarize.check_numbers writes this for each quote it cannot find: the quote's first 80 characters.
NOTE_QUOTE_PREFIX = "引用句不在原文中：「"
NOTE_QUOTE_CHARS = 80
NOTE_LEFT_OUT = "（內容省略）"
_NOTE_QUOTE_END = re.compile(r"」(?=；|$)")


def short_value(item: dict, key: str) -> bool:
    return len(str(item.get(key, ""))) <= MAX_VALUE_CHARS


def note_parts(note: str, cited: list) -> tuple[list[str], list[dict]]:
    """summary_check_note split around its quoted fragments: len(texts) == len(fragments) + 1.
    A number the note repeats that is too long to show is already replaced in texts.

    A fragment is found by comparing with the stored quotes (a quote can hold 」 and ； itself).
    From the whole quote it can be cut again without splitting a number. A fragment with no
    stored quote cannot be checked, so it is left out ({"quote": None})."""
    quotes = [str(c["quote"]) for c in cited if isinstance(c, dict) and c.get("quote") is not None]
    texts, fragments = [], []
    done = 0
    while (at := note.find(NOTE_QUOTE_PREFIX, done)) >= 0:
        start = at + len(NOTE_QUOTE_PREFIX)
        matches = [q for q in quotes if note.startswith(q[:NOTE_QUOTE_CHARS] + "」", start)]
        if matches:
            whole = max(matches, key=len)
            end = start + len(whole[:NOTE_QUOTE_CHARS])
            shown = clip_head(whole, NOTE_QUOTE_CHARS)
        else:                    # leave out as far as the fragment could reach, not past the next one
            following = note.find(NOTE_QUOTE_PREFIX, start)
            bound = min(len(note) if following < 0 else following, start + NOTE_QUOTE_CHARS + 2)
            closings = [m.start() for m in _NOTE_QUOTE_END.finditer(note, start, bound)]
            end = closings[-1] if closings else bound
            shown = None
        texts.append(note[done:start])
        fragments.append({"quote": shown})
        done = end
    texts.append(note[done:])
    if fragments:                                  # a fragment without a closing mark still gets one
        for i in range(1, len(texts)):
            if not texts[i].startswith("」"):
                texts[i] = "」" + texts[i]
    for c in cited:
        if isinstance(c, dict) and not short_value(c, "number"):
            texts = [t.replace(f"數字「{c.get('number')}」", f"數字「{NOTE_LEFT_OUT}」") for t in texts]
    return texts, fragments


def join_note(texts: list[str], fragments: list[dict]) -> str:
    shown = [NOTE_LEFT_OUT if f["quote"] is None else f["quote"] for f in fragments]
    return "".join(t + s for t, s in zip(texts, shown)) + texts[-1]


def csv_cell(value: object) -> str:
    """A spreadsheet runs a cell that starts with = + - @ (a tab or new line can hide it), so
    such a cell gets a leading apostrophe."""
    text = "" if value is None else str(value)
    text = "".join(ch for ch in text if ch != "\x00" and unicodedata.category(ch) != "Cs")
    body = text.lstrip()
    lead = text[:len(text) - len(body)]
    if any(c in lead for c in "\t\r\n") or body.startswith(("=", "+", "-", "@")):
        return "'" + text
    return text


# ---------- one report ----------

def _entries(raw: str | None, kind: type, bad: list[str]) -> list:
    """A stored JSON list whose items are all `kind`. Anything else counts as broken data."""
    if not raw:
        return []
    try:
        data = json.loads(raw)
    except ValueError:
        data = None
    if isinstance(data, list) and all(isinstance(x, kind) for x in data):
        return data
    bad.append(BAD_DATA)
    return []


@dataclass(frozen=True)
class _Entry:
    path: str
    markdown: str
    row: tuple
    flagged: bool


def _flags(r: Report, link: str | None, cited: list) -> list[str]:
    flags = []
    if r.duplicate_of is not None:
        flags.append(f"近似重複（保留的是 #{r.duplicate_of}）")
    if r.content_insufficient:
        flags.append("內容不足")
    if r.status == STATUS_EXCLUDED:
        flags.append("已被系統排除")
    if not r.summary:
        flags.append("尚未摘要")
    if r.summary_check == CHECK_NEEDS_REVIEW:
        note = one_line(join_note(*note_parts(r.summary_check_note or "", cited)))
        flags.append(f"需人工確認（{note}）" if note else "需人工確認")
    if (r.summary_basis or r.filter_basis) == BASIS_SNIPPET_ONLY:
        flags.append("僅依搜尋摘要")
    if has_pdf(r) and r.pdf_source == PDF_SOURCE_UPLOAD:       # public source, but the client gave personal data for it
        flags.append(REGISTRATION_NOTE)
    if r.internal_only:
        flags.append("內部購買，僅限內部使用" if r.source_type == "upload" else "僅限內部使用")
    if link is None and r.source_type != "upload":     # an upload has no public link on purpose (D14)
        flags.append("沒有可用的原文連結")
    return flags


def _filed_by(r: Report, row: ReportCuration) -> str:
    """分類方式. A library the client chose but internal_only overrode is not their choice."""
    if r.internal_only and row.user_library not in (None, INTERNAL_LIBRARY):
        return FORCED_INTERNAL + ("；子資料夾人工" if row.user_category else "")
    return "人工" if row.user_library or row.user_category else "自動"


def _entry(r: Report, row: ReportCuration) -> _Entry:
    library, category = folder_names(effective_value(r, FIELD_LIBRARY, row.user_library),
                                     effective_value(r, FIELD_CATEGORY, row.user_category))
    name = safe_filename(r.id, r.title)
    if r.source_type == "upload":
        name = "[內部購買]" + name
    path = "/".join(check_segment(s) for s in (library, category, name))
    # an upload's only link is its SharePoint link (s20 decision 3, as on the detail page and in the newsletter)
    upload = r.source_type == "upload"
    link = safe_url(r.sharepoint_url) if upload else safe_url(r.url)
    no_link = UPLOAD_NO_LINK if upload else NO_LINK
    bad: list[str] = []
    points = _entries(r.key_points, str, bad)
    numbers = _entries(r.key_numbers, dict, bad)
    readers = _entries(r.readers, dict, bad)
    cited = _entries(r.cited_numbers, object, bad)     # not exported, but the check note repeats it
    if not (all(isinstance(c, dict) and short_value(c, "number") for c in cited)
            and all(short_value(n, "value") for n in numbers)):
        bad.append(BAD_DATA)                       # the same items the report detail does not show
    numbers = [n for n in numbers if short_value(n, "value")]
    if any(not (n.get("value") and n.get("quote")) for n in numbers):
        bad.append(BAD_DATA)                       # a number without its value or source sentence
    flags = _flags(r, link, cited) + bad[:1]
    scores = "；".join(f"{one_line(x.get('reader'))}:{one_line(x.get('score'))}" for x in readers)
    topics = ", ".join(t.strip() for t in (r.topic_ids or "").split(",") if t.strip()) or r.keyword_id

    lines: list[str] = []
    if flags:
        lines += ["> **注意事項**", *[f"> - {_entities(f)}" for f in flags], ""]
    lines += [f"# {escape_line(r.title) or '（沒有標題）'}", ""]
    for label, value in (("編號", r.id), ("發布者", r.publisher), ("發布日期", iso_date(r.published_at)),
                         ("來源網域", r.source_domain), ("主題 ID", topics), ("相關度", r.relevance_level),
                         ("主要讀者", r.primary_reader), ("讀者分數", scores), ("文件庫", library),
                         ("子資料夾", category)):
        lines.append(f"- {label}：{escape_line(value) or '-'}")
    # full report B: a Full Report says what its summary was written from (全文 / 僅網頁介紹)
    full_report = effective_content_type(r, row) == CONTENT_FULL_REPORT
    source_label = SUMMARY_SOURCE_LABELS.get(summary_source(r, row) or "") if full_report else None
    if r.summary_basis == BASIS_REPORT_PDF and not summary_is_from_saved_pdf(r):
        source_label = EARLIER_PDF_LABEL
    if source_label:
        lines.append(f"- 摘要依據：{source_label}")
    if has_pdf(r):
        lines.append(f"- 完整報告 PDF：{PDF_KEPT_NOTE}")
    lines += ["", "## 摘要", "", escape_block(r.summary) or "（尚未摘要）", "", "## 重點", ""]
    lines += [f"- {_no_block_start(escape_line(p))}" for p in points] or ["（無）"]
    lines += ["", "## 關鍵數據", ""]
    # only a report that passed the number check may call its quotes the source's own sentences
    quote_label = VERIFIED_QUOTE if r.summary_check == CHECK_OK else UNVERIFIED_QUOTE
    for n in numbers:
        value = one_line(n.get("value"))
        quote = clip_quote(one_line(n.get("quote")), value)
        lines += [f"- {escape_line(n.get('type')) or '數據'}｜{_entities(value) or '（沒有數值）'}",
                  f"  - {quote_label}：「{_entities(quote)}」" if quote else f"  - {quote_label}：（沒有紀錄）"]
    if not numbers:
        lines.append("（無）")
    lines += ["", "## 原文連結", "", f"<{link}>" if link else no_link, ""]

    check = {CHECK_OK: "通過", CHECK_NEEDS_REVIEW: "需人工確認"}.get(r.summary_check, "")
    basis = r.summary_basis or r.filter_basis
    basis_label = source_label or ("" if not basis else "僅搜尋摘要" if basis == BASIS_SNIPPET_ONLY else "全文")
    values = (r.id, path, one_line(r.title), link or no_link, one_line(r.source_domain), one_line(r.publisher),
              iso_date(r.published_at), iso_utc(r.created_at), library, category,
              _filed_by(r, row), one_line(r.subcategory),
              one_line(topics), one_line(r.relevance_level), one_line(r.primary_reader), scores, basis_label,
              check, "是" if r.internal_only else "否", "；".join(flags), one_line(row.decided_by),
              iso_utc(row.decided_at), "內部購買" if r.source_type == "upload" else "",
              one_line(r.license_scope) if r.source_type == "upload" else "",
              CONTENT_TYPE_LABELS.get(effective_content_type(r, row) or "", ""),
              ACCESS_LABELS.get(effective_access(r, row) or "", ""))
    return _Entry(path, "\n".join(lines), tuple(csv_cell(v) for v in values), bool(flags))


# ---------- the zip ----------

def _metadata_csv(entries: list[_Entry]) -> bytes:
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(CSV_COLUMNS)
    writer.writerows(e.row for e in entries)
    return out.getvalue().encode("utf-8-sig")          # the BOM lets Excel read the Chinese


def build_zip(rows: Sequence[tuple[Report, ReportCuration]], *, created_at: datetime,
              max_reports: int = MAX_REPORTS, max_bytes: int = MAX_BYTES) -> ExportResult:
    """`rows` are the adopted reports with their curation rows. Raises ExportTooLarge over a
    limit and ExportError for an unsafe path; either way no partial zip is returned."""
    if len(rows) > max_reports:
        raise ExportTooLarge(f"超過匯出上限：目前採用 {len(rows)} 篇，一次最多 {max_reports} 篇",
                             code="export.too_many", params={"count": len(rows), "max": max_reports})
    entries, files, total = [], [], 0

    def add(path: str, content: bytes) -> None:
        nonlocal total
        total += len(content)
        if total > max_bytes:
            raise ExportTooLarge(f"超過匯出上限：壓縮前內容超過 {max_bytes / 1024 / 1024:.1f} MB"
                                 f"（目前採用 {len(rows)} 篇）",
                                 code="export.too_large",
                                 params={"max_mb": round(max_bytes / 1024 / 1024, 1), "count": len(rows)})
        files.append((path, content))

    for report, row in sorted(rows, key=lambda pair: pair[0].id):
        entry = _entry(report, row)
        entries.append(entry)
        add(entry.path, entry.markdown.encode("utf-8"))
    add(METADATA_NAME, _metadata_csv(entries))

    stamp = created_at.astimezone(UTC).timetuple()[:6]
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for path, content in [files[-1], *files[:-1]]:        # metadata.csv first
            info = zipfile.ZipInfo(path, date_time=stamp)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16                  # readable after unzipping on macOS
            archive.writestr(info, content)
    return ExportResult(buffer.getvalue(), len(entries), sum(e.flagged for e in entries))
