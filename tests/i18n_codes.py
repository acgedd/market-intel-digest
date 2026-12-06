"""i18n QA contract, Python side. Same table as web/src/test/i18nContract.ts (a test keeps them equal).

docs/planning/i18n_plan.md 3.4 fixes the shape (`code`, `params`, `omitted_code`, `reason_code`, `reason_params`) but not the
names of the codes. These are the names the tests use; backend and frontend workers follow this one list.
Fixed by the plan itself: auth.bad_credentials, omitted.see_source, omitted.see_sharepoint, omitted.internal_no_public.
"""

from __future__ import annotations

import re

ERROR_CODES = {
    "wrongPassword": "auth.bad_credentials",
    "notLoggedIn": "auth.not_logged_in",
    "badOrigin": "request.bad_origin",
    "missingCsrf": "request.missing_csrf",
    "notJson": "request.json_only",
    "invalid": "request.invalid",
    "reportNotFound": "report.not_found",
    "budgetExceeded": "budget.monthly_exceeded",
    "runAlreadyRunning": "settings.run_already_running",
}

OMITTED_CODES = ("omitted.see_source", "omitted.see_sharepoint", "omitted.internal_no_public")

EXCLUDED_CASES = {
    "newsletter.excluded.not_summarized": "還沒有摘要",
    "newsletter.excluded.low_relevance": "相關度不是高或中",
    "newsletter.excluded.insufficient": "內容不足",
    "newsletter.excluded.needs_review": "摘要需人工確認",
    "newsletter.excluded.no_reader": "沒有讀者給 2 分以上",
    "newsletter.excluded.duplicate": "近似重複（和 #7 重複）",
    "newsletter.excluded.over_cap": "超過每份 8 篇上限",
}

# A code is lower-case words joined by dots, or (the s20 upload errors, which already had codes before i18n) one word.
CODE_PATTERN = re.compile(r"^[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*)*$")
