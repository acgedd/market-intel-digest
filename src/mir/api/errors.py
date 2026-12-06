"""One shape for every error the API answers (i18n, docs/planning/i18n_plan.md 3.2 and 3.4):

    {"detail": "<plain Chinese, unchanged>", "code": "<dotted code>", "params": {...}}

`detail` stays for a front end that does not know the code. `code` is what the dashboard translates.
`params` (only when there is something to show) is a flat object of display values: numbers, dates,
limits. Never a path, SQL, a key, a file name or the text of an exception.
"""

from __future__ import annotations

from collections.abc import Mapping

from fastapi import HTTPException

# codes of errors that have no ApiError of their own (the app's handlers and the router's own 404 / 405)
NOT_FOUND = "request.not_found"
METHOD_NOT_ALLOWED = "request.method_not_allowed"
HTTP_ERROR = "request.http_error"
INVALID = "request.invalid"
SERVER_BUSY = "server.busy"
SERVER_BUSY_NOT_SAVED = "server.busy_not_saved"
SERVER_ERROR = "server.internal_error"

_STATUS_CODES = {404: NOT_FOUND, 405: METHOD_NOT_ALLOWED}


class ApiError(HTTPException):
    """An HTTPException that carries a `code` and optional `params` (the handler in app.py writes them out)."""

    def __init__(self, status_code: int, detail: str, *, code: str, params: Mapping | None = None,
                 headers: dict[str, str] | None = None):
        super().__init__(status_code=status_code, detail=detail, headers=headers)
        self.code = code
        self.params = dict(params) if params else None


def error_body(detail: str, code: str, params: Mapping | None = None) -> dict:
    body = {"detail": detail, "code": code}
    if params:
        body["params"] = dict(params)
    return body


def code_for_status(status_code: int) -> str:
    return _STATUS_CODES.get(status_code, HTTP_ERROR)
