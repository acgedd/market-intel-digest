"""One upper bound for every row id the API takes from a request (path, query, header).

SQLite cannot hold a larger number: asking it for one raises an error (500). Each input
keeps its own lower bound.
"""

from __future__ import annotations

import re
from typing import Annotated

from fastapi import Path

MAX_ID = 2 ** 63 - 1                                      # 9223372036854775807

# report ids in a path; query ids use Query(le=MAX_ID)
BoundedId = Annotated[int, Path(le=MAX_ID)]              # below 1 is the route's business
ReportId = Annotated[int, Path(ge=1, le=MAX_ID)]

_HEADER_DIGITS = re.compile(r"[0-9]{1,19}")              # ASCII only: "²".isdigit() is True too


def header_id(value: str | None) -> int | None:
    """An id sent in a header: 0..MAX_ID in ASCII digits. Anything else is None."""
    if value is None or not _HEADER_DIGITS.fullmatch(value.strip()):
        return None
    number = int(value.strip())
    return number if number <= MAX_ID else None
