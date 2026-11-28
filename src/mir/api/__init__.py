"""Stage 2 backend API (FastAPI): login, reports, activity log, live activity (SSE),
and the s21 curation page (adopt or reject, classify, export).

Writes are login, logout and the two curation routes; the reports table is never changed.
Plans: docs/planning/stage2_backend_plan.md, docs/planning/s21_backend_plan.md.

Run: python -m mir api                  (serve on 127.0.0.1:8000)
     python -m mir.api migrate          (once, for a database made before s21)
     python -m mir.api hash-password    (make MIR_ADMIN_PASSWORD_HASH for .env)
"""
