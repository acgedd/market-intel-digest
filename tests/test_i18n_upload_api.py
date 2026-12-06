"""i18n, backend side: upload errors (docs/features/i18n.feature L-06, L-12; plan 3.4: `params` never holds paths,
SQL, keys or file names).

The s20 upload errors already have a `code` (confidential_filename, duplicate, busy, monthly_budget, ...): they keep
those codes (test_upload_api.py checks them) and the front end must be able to translate them. Here: the shape stays
valid, and what the person chose (the file name) never comes back in `params`. No network, no AI.
"""

from __future__ import annotations

import json

import pytest

from tests.i18n_codes import CODE_PATTERN
from tests.test_i18n_api import assert_safe_params
from tests.upload_support import (  # noqa: F401  (fixtures are used by name)
    account, client, make_client, mir_db, ok_pdf, post)

SECRET = "Secret-File-Name-ZZ"


@pytest.fixture(autouse=True)
def ai_key_present(monkeypatch):
    """The upload route checks the AI key before the file (s20 contract order); pretend there is one so the file is checked."""
    from mir import llm
    monkeypatch.setattr(llm, "has_api_key", lambda: True)


CASES = [
    (f"{SECRET}.exe", b"MZ\x90\x00", {}),
    (f"{SECRET} Confidential.pdf", None, {}),
    (f"{SECRET}.doc", b"not really", {}),
    (f"{SECRET}.pdf", b"", {}),
]


@pytest.mark.parametrize("name, data, fields", CASES, ids=["exe", "confidential", "old-format", "empty"])
def test_l12_upload_error_has_a_code_and_the_file_name_is_not_in_params(client, name, data, fields):
    r = post(client, ok_pdf() if data is None else data, name, **fields)
    assert r.status_code >= 400, r.text
    body = r.json()
    assert isinstance(body["detail"], str) and body["detail"]
    assert isinstance(body["code"], str) and CODE_PATTERN.match(body["code"]), body
    assert_safe_params(body)
    assert SECRET not in json.dumps(body.get("params"), ensure_ascii=False), body


def test_l12_upload_missing_field_422_has_a_code(client):
    r = post(client, ok_pdf(), omit=("title",))
    assert r.status_code == 422, r.text
    body = r.json()
    assert isinstance(body["code"], str) and CODE_PATTERN.match(body["code"]), body
    assert_safe_params(body)


def test_l12_upload_without_login_has_the_login_code(make_client):
    anonymous = make_client(log_in=False)
    r = post(anonymous, ok_pdf())
    assert r.status_code == 401
    assert r.json()["code"] == "auth.not_logged_in"
