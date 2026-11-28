"""API settings from environment variables (.env).

Every value the API reads from the environment is parsed and checked here, so a
wrong or missing value stops the API at start-up with a message naming the
variable, instead of failing later. There is no "no password set, so open"
mode: without an account the API does not start.

.env fields (see .env.example):
  MIR_ADMIN_USERNAME        login name
  MIR_ADMIN_PASSWORD_HASH   made by: python -m mir.api hash-password
  MIR_SESSION_PEPPER        random string, at least 32 characters (hash-password prints one)
  COOKIE_SECURE             false on this computer (http), true when deployed (https). Default true
  DOCS_ENABLED              /docs and /openapi.json (login required). false = switched off. Default true
  TRUSTED_PROXIES           proxy IPs or networks whose X-Forwarded-For is believed. Default: none
  MIR_DB_PATH               report database the API reads (default: DATABASE_URL, else mir.db)
  MIR_AUTH_DB_PATH          login database (default: data/auth.db)
  ALLOWED_ORIGINS           extra origins allowed to send writes. Only needed behind a proxy that
                            changes the Host header. Default: none (Origin must match Host)
"""

from __future__ import annotations

import ipaddress
import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

from dotenv import load_dotenv

from mir.db import PROJECT_ROOT
from mir.export import MAX_BYTES, MAX_REPORTS

ENV_PATH = PROJECT_ROOT / ".env"
BACKUPS_DIR = PROJECT_ROOT / "data" / "backups"
DEFAULT_AUTH_DB = PROJECT_ROOT / "data" / "auth.db"
MIN_PEPPER_CHARS = 32

TRUE_WORDS = ("1", "true", "yes", "on")
FALSE_WORDS = ("0", "false", "no", "off")

IpNetwork = ipaddress.IPv4Network | ipaddress.IPv6Network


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


DEFAULT_PORTS = {"http": "80", "https": "443"}


def host_port(netloc: str, scheme: str) -> str:
    """Lower-case host[:port] without the scheme's default port, so equal addresses compare equal."""
    netloc = netloc.lower()
    port = DEFAULT_PORTS.get(scheme)
    return netloc.removesuffix(f":{port}") if port else netloc


def parse_origins(raw: str, name: str = "ALLOWED_ORIGINS") -> tuple[str, ...]:
    """Comma separated origins (scheme://host[:port]). No wildcard, path, query or user name."""
    origins = []
    for part in (p.strip() for p in raw.split(",")):
        if not part:
            continue
        try:
            u = urlsplit(part)
            u.port                                   # raises on a port that is not a number
            ok = (u.scheme in DEFAULT_PORTS and bool(u.hostname) and "*" not in part and "@" not in u.netloc
                  and u.path in ("", "/") and not u.query and not u.fragment)
        except ValueError:
            ok = False
        if not ok:
            raise ApiConfigError(f"{name} 有看不懂的來源：{part!r}（要像 https://mir.example.com，不能有路徑或 *）")
        origins.append(f"{u.scheme}://{host_port(u.netloc, u.scheme)}")
    return tuple(origins)


def parse_networks(raw: str, name: str = "TRUSTED_PROXIES") -> tuple[IpNetwork, ...]:
    nets = []
    for part in (p.strip() for p in raw.split(",")):
        if not part:
            continue
        try:
            nets.append(ipaddress.ip_network(part, strict=False))
        except ValueError:
            raise ApiConfigError(f"{name} 有看不懂的位址：{part!r}（要用 IP 或網段，例如 127.0.0.1,10.0.0.0/8）") from None
    return tuple(nets)


@dataclass(frozen=True)
class ApiSettings:
    admin_username: str = ""
    admin_password_hash: str = ""
    session_pepper: str = ""
    cookie_secure: bool = True
    docs_enabled: bool = True
    trusted_proxies: tuple[IpNetwork, ...] = ()
    db_path: Path | None = None              # None = DATABASE_URL in .env, else <project>/mir.db
    auth_db_path: Path = DEFAULT_AUTH_DB
    keywords_path: Path | None = None        # None = the default keyword workbook in data/

    # write API (s21)
    allowed_origins: tuple[str, ...] = ()    # extra origins allowed to send writes (proxy that rewrites Host)
    write_busy_seconds: float = 5.0          # wait this long for mir.db's write lock, then 503
    export_max_reports: int = MAX_REPORTS    # export zip limits (413 above them); tests lower them
    export_max_bytes: int = MAX_BYTES        # all files together, before compression

    # login (decisions 1 and 2, 2026-11-25)
    session_idle_seconds: int = 12 * 3600
    session_max_seconds: int = 7 * 24 * 3600
    ip_fail_limit: int = 5
    ip_fail_window_seconds: int = 15 * 60
    ip_lock_seconds: int = 15 * 60
    global_fail_limit: int = 50
    global_fail_window_seconds: int = 3600
    global_fail_delay_seconds: float = 2.0
    auth_db_busy_seconds: float = 3.0

    # live activity (SSE); tests make these short
    stream_poll_seconds: float = 1.0
    stream_keepalive_seconds: float = 15.0
    stream_max_seconds: float | None = 3600.0   # the browser reconnects with Last-Event-ID
    stream_batch: int = 200
    max_streams: int = 5



def check_auth_settings(s: ApiSettings) -> None:
    """Raise ApiConfigError naming every missing or wrong login setting."""
    from mir.api.passwords import parse_hash

    problems = []
    if not s.admin_username.strip():
        problems.append("MIR_ADMIN_USERNAME 沒有設定")
    if not s.admin_password_hash.strip():
        problems.append("MIR_ADMIN_PASSWORD_HASH 沒有設定（用 python -m mir.api hash-password 產生）")
    else:
        try:
            parse_hash(s.admin_password_hash)
        except ValueError as exc:
            problems.append(f"MIR_ADMIN_PASSWORD_HASH 格式不對：{exc}")
    if not s.session_pepper:
        problems.append("MIR_SESSION_PEPPER 沒有設定（hash-password 會印一組）")
    elif len(s.session_pepper) < MIN_PEPPER_CHARS:
        problems.append(f"MIR_SESSION_PEPPER 太短，至少 {MIN_PEPPER_CHARS} 個字元")
    if problems:
        raise ApiConfigError("登入設定不完整，API 不啟動：" + "；".join(problems))


def load_api_settings(env: Mapping[str, str] | None = None) -> ApiSettings:
    """Read settings from `env` (default: os.environ after loading .env) and check them."""
    if env is None:
        load_dotenv(ENV_PATH)
        env = os.environ

    def get(name: str) -> str:
        return (env.get(name) or "").strip()

    raw_db, raw_auth = get("MIR_DB_PATH"), get("MIR_AUTH_DB_PATH")
    settings = ApiSettings(
        admin_username=get("MIR_ADMIN_USERNAME"),
        admin_password_hash=get("MIR_ADMIN_PASSWORD_HASH"),
        session_pepper=get("MIR_SESSION_PEPPER"),
        cookie_secure=parse_bool(env, "COOKIE_SECURE", True),
        docs_enabled=parse_bool(env, "DOCS_ENABLED", True),
        trusted_proxies=parse_networks(get("TRUSTED_PROXIES")),
        allowed_origins=parse_origins(get("ALLOWED_ORIGINS")),
        db_path=Path(raw_db).expanduser().resolve() if raw_db else None,
        auth_db_path=Path(raw_auth).expanduser().resolve() if raw_auth else DEFAULT_AUTH_DB,
    )
    check_auth_settings(settings)
    return settings
