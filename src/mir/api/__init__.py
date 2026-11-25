"""Stage 2 backend API (FastAPI): login, reports, activity log, live activity (SSE).

Read-only except login and logout. Plan: docs/planning/stage2_backend_plan.md.

Run: python -m mir api                  (serve on 127.0.0.1:8000)
     python -m mir.api hash-password    (make MIR_ADMIN_PASSWORD_HASH for .env)
"""
