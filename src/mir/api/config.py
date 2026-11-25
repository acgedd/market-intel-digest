"""API settings from environment variables (.env).

Every value the API reads from the environment is parsed and checked here, so a
wrong or missing value stops the API at start-up with a message naming the
variable, instead of failing later.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

from mir.db import PROJECT_ROOT

ENV_PATH = PROJECT_ROOT / ".env"
BACKUPS_DIR = PROJECT_ROOT / "data" / "backups"

TRUE_WORDS = ("1", "true", "yes", "on")
FALSE_WORDS = ("0", "false", "no", "off")


class ApiConfigError(ValueError):
    pass


def parse_bool(env: Mapping[str, str], name: str, default: bool) -> bool:
    raw = (env.get(name) or "").strip().lower()
    if not raw:
        return default
    if raw in TRUE_WORDS:
        return True
    if raw in FALSE_WORDS:
        return False
    raise ApiConfigError(f"{name} 只能是 true 或 false，目前是 {raw!r}")


@dataclass(frozen=True)
class ApiSettings:
    db_path: Path | None = None       # MIR_DB_PATH; None = DATABASE_URL in .env, else <project>/mir.db


def load_api_settings(env: Mapping[str, str] | None = None) -> ApiSettings:
    """Read settings from `env` (default: os.environ after loading .env)."""
    if env is None:
        load_dotenv(ENV_PATH)
        env = os.environ
    raw_db = (env.get("MIR_DB_PATH") or "").strip()
    return ApiSettings(db_path=Path(raw_db).expanduser().resolve() if raw_db else None)
