"""A message plus a code the dashboard can translate (i18n, docs/planning/i18n_plan.md 3.2).

Domain errors (curation, export, English version, newsletter, settings) subclass CodedError. `str(exc)` stays the
plain Chinese sentence shown today; `exc.code` is a dotted code and `exc.params` a flat object of display values
(numbers, limits). The API (mir.api.errors) puts both next to `detail`. Never put a path, SQL, a key, a file name or
an exception text in params.
"""

from __future__ import annotations


class CodedError(Exception):
    code: str = ""                         # the subclass's default; an instance may set its own
    params: dict | None = None

    def __init__(self, message: str = "", *, code: str | None = None, params: dict | None = None):
        super().__init__(message)
        if code is not None:
            self.code = code
        self.params = dict(params) if params else None
