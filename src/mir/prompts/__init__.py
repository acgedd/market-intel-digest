"""Prompt files live next to this module as <name>.md.

Placeholders use $name (string.Template), so JSON braces in prompts are safe.
A missing placeholder raises KeyError instead of sending a broken prompt.
"""

from __future__ import annotations

from pathlib import Path
from string import Template

PROMPT_DIR = Path(__file__).resolve().parent


def load_prompt(name: str, **values: str) -> str:
    path = PROMPT_DIR / f"{name}.md"
    if not path.exists():
        raise FileNotFoundError(f"找不到 prompt 檔：{path}")
    text = path.read_text(encoding="utf-8")
    return Template(text).substitute(**values) if values else text
