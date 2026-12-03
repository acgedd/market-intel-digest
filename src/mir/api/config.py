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
  TRUSTED_PROXIES           proxy IPs or networks whose X-Real-IP (client IP for the login limit) is
                            believed. X-Forwarded-For and X-Forwarded-Host are never read. Default: none
  MIR_DEBUG_LOGIN_IP        true = print the IP each failed login is counted under to the log
                            (deployment check only; never the name or password). Default false
  MIR_DB_PATH               report database the API reads (default: DATABASE_URL, else mir.db)
  MIR_AUTH_DB_PATH          login database (default: data/auth.db)
  MIR_WEB_DIST              production mode: folder of the built front end (web/dist). The API then also
                            serves the pages on the same address. Relative = from the project root.
                            Default empty: the API serves no pages (development uses the Vite server)
  MIR_TOPIC_NAMES           topic name file (data/topic_names.json, made by the bundle script). The report
                            filters then take the Chinese topic names from it and never read the keyword
                            workbook. Relative = from the project root. A missing or wrong file stops the API.
                            Default empty: names come from the keyword workbook in data/
  MIR_KEYWORDS             keyword file for the scheduled search (data/keywords.json, made by the bundle script).
                            "~" and relative paths work like MIR_TOPIC_NAMES. Not read at start: a wrong or
                            missing file stops the scheduled run, with a message on the row. Empty = none
  MIR_SCHEDULER             true = this server runs the weekly search by itself and lets the settings page
                            start one. Default false
  MIR_ALLOWED_ORIGINS       extra origins allowed to log in, log out and save changes. Needed behind a
                            proxy that changes the Host header (X-Forwarded-Host is never read).
                            Default: none (the Origin header must match Host)
"""

from __future__ import annotations

import ipaddress
import os
import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

from dotenv import load_dotenv

from mir import topic_names
from mir.db import PROJECT_ROOT
from mir.export import MAX_BYTES, MAX_REPORTS

ENV_PATH = PROJECT_ROOT / ".env"
BACKUPS_DIR = PROJECT_ROOT / "data" / "backups"
DEFAULT_AUTH_DB = PROJECT_ROOT / "data" / "auth.db"
MIN_PEPPER_CHARS = 32

TRUE_WORDS = ("1", "true", "yes", "on")
FALSE_WORDS = ("0", "false", "no", "off")
INDEX_ASSET_PATTERN = re.compile(r"""(?:src|href)=["']/assets/([^"']*)["']""")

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


def parse_origins(raw: str, name: str = "MIR_ALLOWED_ORIGINS") -> tuple[str, ...]:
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


def parse_project_path(raw: str) -> Path | None:
    """MIR_WEB_DIST, MIR_TOPIC_NAMES: empty = off. A relative path is relative to the project root, not the cwd."""
    if not raw:
        return None
    path = Path(raw).expanduser()
    return (path if path.is_absolute() else PROJECT_ROOT / path).resolve()


def read_topic_names(path: Path) -> dict[str, str]:
    """MIR_TOPIC_NAMES: {topic ID: Chinese name}. A configured file that cannot be used stops the API."""
    try:
        return topic_names.load_topic_names(path)
    except topic_names.TopicNamesError as exc:
        raise ApiConfigError(f"MIR_TOPIC_NAMES 指的主題名稱檔不能用：{exc}：{path}"
                             "（重新打包產生這個檔案，或清空 MIR_TOPIC_NAMES）") from exc


def check_web_dist(path: Path) -> None:
    """Raise ApiConfigError unless `path` is a complete front-end build (index.html and its assets)."""
    def wrong(why: str) -> ApiConfigError:
        return ApiConfigError(f"MIR_WEB_DIST {why}：{path}（先在 web/ 執行 npm run build，或清空 MIR_WEB_DIST）")

    if not path.is_dir():
        raise wrong("指的資料夾不存在")
    index, assets = path / "index.html", path / "assets"
    if not index.is_file():
        raise wrong("裡面沒有 index.html")
    if not assets.is_dir() or not any(p.is_file() for p in assets.iterdir()):
        raise wrong("裡面沒有 assets/ 的建置檔")
    missing = [name for name in INDEX_ASSET_PATTERN.findall(index.read_text(encoding="utf-8"))
               if not (assets / name).is_file()]
    if missing:
        raise wrong(f"的 index.html 用到的檔案不在 assets/（{'、'.join(missing)}），建置不完整")


@dataclass(frozen=True)
class ApiSettings:
    admin_username: str = ""
    admin_password_hash: str = ""
    session_pepper: str = ""
    cookie_secure: bool = True
    docs_enabled: bool = True
    trusted_proxies: tuple[IpNetwork, ...] = ()
    debug_login_ip: bool = False             # MIR_DEBUG_LOGIN_IP: log the IP a failed login is counted under
    db_path: Path | None = None              # None = DATABASE_URL in .env, else <project>/mir.db
    auth_db_path: Path = DEFAULT_AUTH_DB
    keywords_path: Path | None = None        # MIR_KEYWORDS (keywords.json). None = the default keyword workbook in data/
    scheduler_enabled: bool = False          # MIR_SCHEDULER: weekly schedule thread and "run now"
    web_dist: Path | None = None             # None = web mode off (no pages served)
    topic_names_path: Path | None = None     # None = topic names come from the keyword workbook

    # write API (s21)
    allowed_origins: tuple[str, ...] = ()    # extra origins for login, logout and writes (proxy that rewrites Host)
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
        debug_login_ip=parse_bool(env, "MIR_DEBUG_LOGIN_IP", False),
        allowed_origins=parse_origins(get("MIR_ALLOWED_ORIGINS")),
        db_path=Path(raw_db).expanduser().resolve() if raw_db else None,
        auth_db_path=Path(raw_auth).expanduser().resolve() if raw_auth else DEFAULT_AUTH_DB,
        web_dist=parse_project_path(get("MIR_WEB_DIST")),
        topic_names_path=parse_project_path(get("MIR_TOPIC_NAMES")),
        keywords_path=parse_project_path(get("MIR_KEYWORDS")),
        scheduler_enabled=parse_bool(env, "MIR_SCHEDULER", False),
    )
    check_auth_settings(settings)
    if settings.web_dist is not None:
        check_web_dist(settings.web_dist)
    if settings.topic_names_path is not None:
        read_topic_names(settings.topic_names_path)
    return settings
