"""Is a downloaded PDF the report it was looked for, or another file the page links to (terms, a brochure)?

The words of the report's title are looked for in what the PDF says about itself: the text of the link, the file
name in its URL, the title stored inside the PDF, and the first TEXT_CHARS characters of its text. No AI, no
network. The word lists and the number of words are in config/fullreport.toml.

Words: lower-cased runs of letters and digits with MIN_WORD_CHARS characters or more; Chinese and Japanese text has
no spaces, so every two characters in a row are one word. Years, and the words that stand in many titles
(title_generic_words), count but are not enough on their own.

A title made only of such general words ("2025 Annual Report") cannot be told apart from other files by the text,
where those words always occur: all of them must then be in the link text, the file name or the PDF's own title.
"""

from __future__ import annotations

import re
import unicodedata
from urllib.parse import unquote, urlsplit

from mir.settings import FullReportSettings

TEXT_CHARS = 3000
MIN_WORD_CHARS = 3
MIN_INNER_WORD_CHARS = 5        # a word of this length is also found inside a file name written without spaces
SHORT_TITLE_WORDS = 4           # a title with fewer usable words needs only half of them

_CJK = "぀-ヿ㐀-䶿一-鿿豈-﫿가-힯"
_RUN = re.compile(rf"[{_CJK}]+|[^\W_{_CJK}]+")
_LOOSE_CJK = re.compile(rf"(?<=[{_CJK}])\s+(?=[{_CJK}])")       # PDF text often has a space between two characters
_IS_CJK = re.compile(rf"[{_CJK}]")
_YEAR = re.compile(r"(19|20)\d\d")


def _plain(text: str | None) -> str:
    return _LOOSE_CJK.sub("", unicodedata.normalize("NFKC", text or "").lower())


def _words(plain: str) -> set[str]:
    found = set()
    for run in _RUN.findall(plain):
        if _IS_CJK.match(run):
            found.update(run[i:i + 2] for i in range(len(run) - 1))
        elif len(run) >= MIN_WORD_CHARS:
            found.add(run)
    return found


def _title_words(title: str | None, settings: FullReportSettings) -> tuple[set[str], set[str]]:
    """(words about the subject, general words and years) of a title; the stop words are in neither."""
    plain = _plain(title)
    for word in sorted(settings.title_stop_words, key=len, reverse=True):
        if _IS_CJK.search(word):        # taken out first, so no pair of characters is made across it
            plain = plain.replace(word, " ")
    words = _words(plain) - set(settings.title_stop_words)
    general = set().union(*(_words(word) for word in settings.title_generic_words))
    subject = {word for word in words if word not in general and not _YEAR.fullmatch(word)}
    return subject, words - subject


def _file_name(url: str) -> str:
    try:
        name = unquote(urlsplit(url).path).rsplit("/", 1)[-1]
    except ValueError:
        return ""
    return re.sub(r"\.pdf$", "", name, flags=re.IGNORECASE)


def _names_another_document(plain: str, title: str, settings: FullReportSettings) -> bool:
    """`plain` (a file name or a link text) has one of other_document_words, as whole words, and the title does not."""
    spaced, in_title = (f" {' '.join(_RUN.findall(text))} " for text in (plain, title))
    for phrase in settings.other_document_words:
        wanted = phrase if _IS_CJK.search(phrase) else f" {phrase} "
        if wanted in spaced and wanted not in in_title:
            return True
    return False


def pdf_matches_title(title: str | None, *, link_text: str, urls: tuple[str, ...], pdf_title: str | None, text: str,
                      settings: FullReportSettings) -> bool:
    """True when the PDF can be taken for the report called `title`. urls: where the PDF was linked and where it
    came from after redirects. text: the text of the PDF (only its start is read)."""
    subject, general = _title_words(title, settings)
    names = [_plain(_file_name(url)) for url in urls]
    link = _plain(link_text)
    # a link text may mention other things next to the report: it only counts when it does not name the subject
    doubtful = names + ([] if subject & _words(link) else [link])
    if any(_names_another_document(name, _plain(title), settings) for name in doubtful):
        return False
    if not subject and not general:
        return True                     # nothing to compare with

    label = " ".join([link, *names, _plain((pdf_title or "")[:TEXT_CHARS])])
    labelled = _words(label) | {word for word in subject | general if len(word) >= MIN_INNER_WORD_CHARS
                                and any(word in name for name in names)}
    if not subject:
        wanted = {word for word in general if not _YEAR.fullmatch(word)} or general
        return wanted <= labelled
    hits = (subject | general) & (labelled | _words(_plain(text[:TEXT_CHARS])))
    total = len(subject) + len(general)
    enough = len(hits) >= settings.min_title_match_words or (total < SHORT_TITLE_WORDS and len(hits) * 2 >= total)
    return enough and bool(hits & subject)
