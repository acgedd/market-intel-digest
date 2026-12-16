"""Is a downloaded PDF the report it was looked for, or another file the page links to (a brief, a cited paper)?

Calling another document the full text of a report is much worse than missing the report, so in doubt the answer is
no. No AI, no network: the report's title is compared with what the PDF says about itself (the text of the link, the
file name, the title stored in the PDF, the first TEXT_CHARS characters of its text). Word lists and numbers are in
config/fullreport.toml.

The words of a title:
- lower-cased runs of letters and digits with 3 characters or more, and 2-character terms written in capitals or with
  a digit (OT, AI, 5G). Chinese and Japanese have no spaces: what is left of a run of characters after the stop words
  and general words were taken out is ONE word, found when at least half of its pairs of characters are.
- title_stop_words are no words at all. Years and title_generic_words are general: they count, never alone. The rest
  is the subject. The words of the site itself (its host, its publisher, the site name after the title's last
  separator) are neither: every file of a vendor names the vendor.

A PDF is taken for the report when one of these holds (pdf_matches_title):
a. the whole title stands in the PDF's own title or in the start of its text (a title made only of general words:
   at the very start), or the file name, the link or the PDF's title is itself a longer piece of the title;
b. link, file name and PDF title together have min_title_match_words of its words, one of them a subject word, and
   together with the start of the text min_title_match_share of its subject words;
c. the start of the text alone has TEXT_ONLY_SHARE of the subject words and TEXT_ONLY_WORDS of them. Not on a page
   that asks for personal data (below);
d. title and PDF are written in different scripts (a Chinese page about an English report): the Latin terms of the
   title stand in the file name or the link, or it is the only PDF of the page, on the same site, behind a link with
   a download word in the script of the title.
On a page that asks for personal data only the names count: link, file name and PDF title have GATED_SHARE of all
words of the title or the whole title, or the cover begins with the title. Its free files are normally other documents.
A file whose names and cover show only other years than the title, or with one of other_document_words in its name, is
another document.

These rules only decide which file is kept. Whether it is the report is asked once more before its text is summarized
(identity.py): a product overview uses the same words as the report.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass
from functools import lru_cache
from urllib.parse import unquote, urlsplit

from mir.settings import FullReportSettings

TEXT_CHARS = 3000
COVER_CHARS = 200               # where a title made only of general words has to stand
MIN_WORD_CHARS = 3
MIN_INNER_WORD_CHARS = 5        # a word of this length is also found inside a file name written without spaces
MIN_JOINED_CHARS = 6            # "cyber security" in a text also reads "cybersecurity"
MIN_CJK_TITLE_CHARS = 4
MAX_TITLE_CHARS = 300           # more is no title; only this much of it is compared
COVER_YEAR_CHARS = 300          # where a cover names its year
GATED_SHARE = 0.8
LONG_PIECE_WORDS = 3            # a file name that is a piece of the title: this many words, two of the subject
TEXT_ONLY_SHARE = 0.8
TEXT_ONLY_WORDS = 3
FEW_CJK, MOSTLY_CJK = 0.05, 0.5
MIN_LETTERS_TO_JUDGE_SCRIPT = 20

_CJK = "぀-ヿ㐀-䶿一-鿿豈-﫿가-힯"
_RUN = re.compile(rf"[{_CJK}]+|[^\W_{_CJK}]+")
_IS_CJK = re.compile(rf"[{_CJK}]")
_SPACE_AT_CJK = re.compile(rf"(?<=[{_CJK}]) | (?=[{_CJK}])")
_YEAR = re.compile(r"(19|20)\d\d")
_SEPARATOR = re.compile(r"\s[|\-–—]\s|｜|\|")
# two-letter words that are only capitals because the whole title is
_SMALL_WORDS = frozenset("am an as at be by do go he if in is it me my no of on or so to up us we".split())
_HOST_NOISE = frozenset("www com co org net gov edu ac gob or ne go idv eu".split())


def _nfkc(text: str | None) -> str:
    return unicodedata.normalize("NFKC", text or "")


def _stem(word: str) -> str:
    """Singular and plural of a longer word are the same word (studies, study)."""
    if len(word) > 5 and word.endswith("ies"):
        return word[:-3] + "y"
    return word[:-1] if len(word) > 4 and word.endswith("s") and not word.endswith("ss") else word


def _canonical(text: str | None) -> str:
    """Words in lower case with one space between them, none next to a Chinese character (a PDF often has some)."""
    return _SPACE_AT_CJK.sub("", " ".join(_RUN.findall(_nfkc(text).lower())))


def _has_phrase(phrase: str, text: str) -> bool:
    """`phrase` in `text` (both canonical), not in the middle of a longer Latin word or number."""
    if not phrase or phrase not in text:        # the second only saves time
        return False
    start = "" if _IS_CJK.match(phrase[0]) else rf"(?<![^\W_{_CJK}])"
    end = "" if _IS_CJK.match(phrase[-1]) else rf"(?![^\W_{_CJK}])"
    return re.search(start + re.escape(phrase) + end, text) is not None


# ---------- other documents, hosts ----------

@lru_cache(maxsize=8)
def _phrases(words: tuple[str, ...]) -> tuple[str, ...]:
    return tuple(_canonical_stems(word) for word in words)


def _canonical_stems(text: str | None) -> str:
    return _SPACE_AT_CJK.sub("", " ".join(_stem(x) for x in _RUN.findall(_nfkc(text).lower())))


def names_another_document(text: str, title: str | None, settings: FullReportSettings) -> bool:
    """`text` (a file name, a link text, the path of a URL) has one of other_document_words, as whole words, and the
    title of the report does not: a sample, a brochure, the terms of the site."""
    spoken = _canonical_stems(text)
    named = [phrase for phrase in _phrases(settings.other_document_words) if _has_phrase(phrase, spoken)]
    if not named:
        return False
    in_title = _canonical_stems((title or "")[:MAX_TITLE_CHARS])
    return not all(_has_phrase(phrase, in_title) for phrase in named)


def url_words(url: str) -> str:
    """The path of a URL as it would be read (percent-encoding resolved, without the .pdf at its end)."""
    try:
        path = unquote(urlsplit(url).path)
    except ValueError:
        return ""
    return re.sub(r"\.pdf$", "", path, flags=re.IGNORECASE)


def _site(host: str) -> str:
    labels = [x for x in host.lower().strip(".").split(".") if x]
    keep = 3 if len(labels) > 2 and len(labels[-1]) == 2 and labels[-2] in _HOST_NOISE else 2
    return ".".join(labels[-keep:])


def same_site(a: str, b: str) -> bool:
    """Two hosts of one registered domain (cdn.vendor.com and www.vendor.com; not a.com.tw and b.com.tw)."""
    return bool(a) and _site(a) == _site(b)


# ---------- the title ----------

@dataclass(frozen=True)
class _Title:
    phrase: str                     # the title without the site name, canonical
    whole_counts: bool              # it has enough words that are no stop words to be told apart
    subject: frozenset[str]
    general: frozenset[str]         # words that stand in many titles, and years
    stop: frozenset[str]

    @property
    def years(self) -> set[str]:
        return {word for word in self.general if _YEAR.fullmatch(word)}

    @property
    def is_cjk(self) -> bool:
        return len("".join(_IS_CJK.findall(self.phrase))) >= 2


def _site_words(host: str, publisher: str | None) -> tuple[set[str], set[str]]:
    """(Latin words, Chinese names) that name the site and not a subject."""
    words = {part for label in host.lower().split(".")[:-1] for part in _RUN.findall(label)}
    spoken = _RUN.findall(_nfkc(publisher).lower())
    words |= {word for word in spoken if not _IS_CJK.match(word)}
    return ({_stem(word) for word in words if len(word) > 1} - _HOST_NOISE,
            {word for word in spoken if _IS_CJK.match(word) and len(word) > 1})


def _without_site_name(title: str, host: str, publisher: str | None, site: set[str],
                       site_cjk: set[str]) -> tuple[str, set[str]]:
    """The title without " | Vendor" at its end, and the words of what was taken away. Only what looks like the name
    of this site goes: it shares a word with the host or the publisher and has hardly any other."""
    cuts = list(_SEPARATOR.finditer(title))
    if not cuts:
        return title, set()
    rest, name = title[:cuts[-1].start()], title[cuts[-1].end():]
    words = [_stem(word) for word in _RUN.findall(name.lower())]
    joined = "".join(_RUN.findall(name.lower()))
    known = [word for word in words if word in site or any(word in x or x in word for x in site_cjk)]
    is_host = len(joined) > 3 and joined in re.sub(r"[^a-z0-9]", "", host.lower())
    if not rest.strip() or not words or not (is_host or (known and len(words) - len(known) <= 2)):
        return title, set()
    return rest, set(words)


def _title_of(title: str | None, host: str, publisher: str | None, settings: FullReportSettings) -> _Title:
    return _read_title(title, host, publisher, settings.title_stop_words, settings.title_generic_words)


@lru_cache(maxsize=64)
def _read_title(title: str | None, host: str, publisher: str | None, stop_words: tuple[str, ...],
                generic_words: tuple[str, ...]) -> _Title:
    """The words of a title; read once for all links of a page."""
    return _title_parts((title or "")[:MAX_TITLE_CHARS], host, publisher, stop_words, generic_words)


def _title_parts(title: str, host: str, publisher: str | None, stop_words: tuple[str, ...],
                 generic_words: tuple[str, ...]) -> _Title:
    text = _nfkc(title)
    site, site_cjk = _site_words(host, publisher)
    text, name = _without_site_name(text, host, publisher, site, site_cjk)
    site |= {word for word in name if not _IS_CJK.match(word)}
    site_cjk |= {word for word in name if _IS_CJK.match(word) and len(word) > 1}
    stop = {_stem(word) for word in stop_words}
    generic = {_stem(word) for word in generic_words}

    shouted = not any(c.islower() for c in text)
    latin = set()
    for run in _RUN.findall(text):
        low = run.lower()
        term = (len(run) == 2 and not run.isdigit() and (run.isupper() or any(c.isdigit() for c in run))
                and not (shouted and low in _SMALL_WORDS))
        if not _IS_CJK.match(run) and (len(run) >= MIN_WORD_CHARS or term):
            latin.add(_stem(low))
    latin -= stop
    phrase = _canonical(text)

    def take_out(runs: str, words) -> str:
        for word in sorted((w for w in words if _IS_CJK.search(w)), key=len, reverse=True):
            runs = runs.replace(word, " ")
        return runs

    cjk = " ".join(run for run in phrase_runs(phrase) if _IS_CJK.match(run))
    said = take_out(cjk, stop_words)
    general = {word for word in latin if word in generic or _YEAR.fullmatch(word)}
    general |= {word for word in generic_words if _IS_CJK.search(word) and word in said}
    subject = {word for word in latin if word not in general and word not in site}
    subject |= {run for run in take_out(take_out(said, generic_words), site_cjk).split() if len(run) > 1}
    return _Title(phrase=phrase, subject=frozenset(subject), general=frozenset(general), stop=frozenset(stop),
                  whole_counts=len(latin) >= 2 or len("".join(said.split())) >= MIN_CJK_TITLE_CHARS
                  or bool(latin and len("".join(said.split())) > 1))


def phrase_runs(canonical: str) -> list[str]:
    return _RUN.findall(canonical)


# ---------- what the PDF says ----------

class _Said:
    """Texts in which the words of a title are looked for."""

    def __init__(self, *texts: str | None, names: tuple[str, ...] = ()):
        canonical = [_canonical(text) for text in (*texts, *names)]
        self.text = " \n ".join(canonical)
        self.names = [_canonical(name) for name in names]
        self.words: set[str] = set()
        for text in canonical:
            runs = [run for run in phrase_runs(text) if not _IS_CJK.match(run)]
            self.words.update(_stem(run) for run in runs)
            self.words.update(_stem(a + b) for a, b in zip(runs, runs[1:]) if len(a) + len(b) >= MIN_JOINED_CHARS)

    @property
    def years(self) -> set[str]:
        return {word for word in self.words if _YEAR.fullmatch(word)}

    def pairs(self, run: str) -> float:
        """Share of the pairs of characters of a Chinese word that are there."""
        pairs = [run[i:i + 2] for i in range(len(run) - 1)]
        return sum(pair in self.text for pair in pairs) / len(pairs)

    def has(self, word: str) -> bool:
        if _IS_CJK.match(word):
            return self.pairs(word) >= 0.5
        return word in self.words or (len(word) >= MIN_INNER_WORD_CHARS and any(word in x for x in self.names))

    def found(self, words) -> set[str]:
        return {word for word in words if self.has(word)}


def _named(title: _Title, said: _Said, minimum: int) -> bool:
    """Enough words of the title, one of them of its subject. A long Chinese word that is there completely counts
    twice: it is usually the whole subject."""
    subject, general = said.found(title.subject), said.found(title.general)
    complete = [x for x in subject if _IS_CJK.match(x) and len(x) >= MIN_CJK_TITLE_CHARS and said.pairs(x) == 1]
    return bool(subject) and len(subject) + len(general) + len(complete) >= minimum


def file_names_report(url: str, title: str | None, settings: FullReportSettings) -> bool:
    """The file name of a URL alone has enough words of the title."""
    name = url_words(url).rsplit("/", 1)[-1]
    return _named(_title_of(title, "", None, settings), _Said(names=(name,)), settings.min_title_match_words)


def link_scorer(title: str | None, settings: FullReportSettings, host: str = "",
                publisher: str | None = None) -> Callable[[str, str], int] | None:
    """A function (link text, URL) -> how well the link names the report: how many words of the title are in its text
    and the path of its URL, 0 without a word of the subject. None for a title without a subject (nothing to compare)."""
    wanted = _title_of(title, host, publisher, settings)
    if not wanted.subject:
        return None

    def score(link_text: str, url: str) -> int:
        said = _Said(link_text, names=(url_words(url),))
        subject = said.found(wanted.subject)
        return len(subject) + len(said.found(wanted.general)) if subject else 0
    return score


def _is_piece_of_title(text: str, title: _Title) -> bool:
    """A file name (link text, PDF title) that is a longer piece of the title, word for word."""
    words = {_stem(run) for run in phrase_runs(text)} - title.stop
    return (len(words) >= LONG_PIECE_WORDS and len(words & title.subject) >= 2 and _has_phrase(text, title.phrase))


def _cjk_share(text: str) -> float | None:
    cjk = len(_IS_CJK.findall(text))
    letters = sum(c.isalpha() for c in text)
    return cjk / letters if letters >= MIN_LETTERS_TO_JUDGE_SCRIPT else None


def _has_download_word(link_text: str, cjk: bool, settings: FullReportSettings) -> bool:
    link = _canonical(link_text)
    return any(_canonical(word) in link if cjk else _has_phrase(_canonical(word), link)
               for word in settings.link_words if bool(_IS_CJK.search(word)) == cjk)


def pdf_matches_title(title: str | None, *, link_text: str, urls: tuple[str, ...], pdf_title: str | None, text: str,
                      settings: FullReportSettings, host: str = "", publisher: str | None = None, gated: bool = False,
                      only_pdf: bool = False) -> bool:
    """True when the PDF can be taken for the report called `title` (the rules are at the top of this file).
    urls: where the PDF was linked and where it came from after redirects. text: the text of the PDF (only its start
    is read). host, publisher: of the report's page. gated: the page the link is on asks for personal data.
    only_pdf: that page has no other PDF."""
    wanted = _title_of(title, host, publisher, settings)
    names = tuple(url_words(url).rsplit("/", 1)[-1] for url in urls)
    minimum = settings.min_title_match_words
    if any(names_another_document(name, title, settings) for name in names):
        return False
    if not _named(wanted, _Said(names=names), minimum) and names_another_document(link_text, title, settings):
        return False

    pdf_title, start = (pdf_title or "")[:TEXT_CHARS], text[:TEXT_CHARS]
    label = _Said(link_text, pdf_title, names=names)
    years = label.years | _Said(start[:COVER_YEAR_CHARS]).years
    if wanted.years and years and not wanted.years & years:
        return False                    # the edition of another year
    cover = _canonical(start)
    if gated:
        usable = wanted.subject | wanted.general
        whole = wanted.whole_counts and (cover.startswith(wanted.phrase) or any(
            _has_phrase(wanted.phrase, _canonical(x)) for x in (link_text, pdf_title, *names)))
        return whole or bool(wanted.subject) and len(label.found(usable)) >= GATED_SHARE * len(usable)
    if wanted.whole_counts:
        if _has_phrase(wanted.phrase, _canonical(pdf_title)) or _has_phrase(
                wanted.phrase, cover if wanted.subject else cover[:COVER_CHARS]):
            return True
    if any(_is_piece_of_title(_canonical(piece), wanted) for piece in (*names, link_text, pdf_title)):
        return True

    everything = _Said(link_text, pdf_title, start, names=names)
    if _named(wanted, label, minimum) and (
            len(everything.found(wanted.subject)) >= settings.min_title_match_share * len(wanted.subject)):
        return True
    in_text = _Said(start).found(wanted.subject)
    if len(in_text) >= max(TEXT_ONLY_WORDS, TEXT_ONLY_SHARE * len(wanted.subject)):
        return True

    share = _cjk_share(start)
    if share is None or not (share < FEW_CJK if wanted.is_cjk else share > MOSTLY_CJK):
        return False
    terms = {word for word in wanted.subject | wanted.general if not _IS_CJK.match(word)}
    found = _Said(link_text, names=names).found(terms)
    if len(found) >= 2 and found & wanted.subject:
        return True
    return (only_pdf and _has_download_word(link_text, wanted.is_cjk, settings)
            and all(same_site(host, urlsplit(url).hostname or "") for url in urls))
