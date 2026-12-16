"""Prompt files live next to this module as <name>.md.

Placeholders use $name (string.Template), so JSON braces in prompts are safe.
A missing placeholder raises KeyError instead of sending a broken prompt.
"""

from __future__ import annotations

import re
from pathlib import Path
from string import Template

PROMPT_DIR = Path(__file__).resolve().parent


def load_prompt(name: str, **values: str) -> str:
    path = PROMPT_DIR / f"{name}.md"
    if not path.exists():
        raise FileNotFoundError(f"找不到 prompt 檔：{path}")
    text = path.read_text(encoding="utf-8")
    return Template(text).substitute(**values) if values else text


_TAG_RE = re.compile(r"<\s*+(?:/\s*+)?+(?:report_content|source_text)(?![A-Za-z0-9_])", re.IGNORECASE)


def bracket_tags(text: str, opening: re.Pattern) -> str:
    """Every tag that starts as `opening` describes, up to its ">", loses the angle brackets: <x a> becomes [x a].
    The text is read once from start to end, whatever it holds: a tag without a ">" ends the search, because no
    later one has a ">" either."""
    out, done = [], 0
    while (start := opening.search(text, done)) and (end := text.find(">", start.end())) >= 0:
        out += [text[done:start.start()], "[", text[start.start():end + 1].strip("<>").strip(), "]"]
        done = end + 1
    return "".join(out) + text[done:]


def neutralize_tags(text: str) -> str:
    """Make report text unable to close or open the <report_content> / <source_text>
    blocks it is placed in (prompt-injection guard): the tags become [report_content]."""
    return bracket_tags(text, _TAG_RE)
