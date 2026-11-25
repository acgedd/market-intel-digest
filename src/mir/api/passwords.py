"""Password hashing with the built-in hashlib.scrypt (stage 2 decision 7).

Stored format (one line in .env):  scrypt$<n>$<r>$<p>$<salt base64>$<hash base64>
Each password gets its own random salt. The parameters are stored with the
hash, so a stronger setting later still verifies old hashes.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import secrets

SCHEME = "scrypt"
DEFAULT_N = 2 ** 15
DEFAULT_R = 8
DEFAULT_P = 1
SALT_BYTES = 16
KEY_BYTES = 32
MAX_N = 2 ** 20
MIN_PASSWORD_CHARS = 12


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def _derive(password: str, salt: bytes, n: int, r: int, p: int) -> bytes:
    return hashlib.scrypt(password.encode("utf-8"), salt=salt, n=n, r=r, p=p,
                          maxmem=256 * r * n + 16 * 1024 * 1024, dklen=KEY_BYTES)


def hash_password(password: str, *, n: int = DEFAULT_N, r: int = DEFAULT_R, p: int = DEFAULT_P) -> str:
    if not password:
        raise ValueError("密碼不能是空的")
    salt = secrets.token_bytes(SALT_BYTES)
    return "$".join([SCHEME, str(n), str(r), str(p), _b64(salt), _b64(_derive(password, salt, n, r, p))])


def parse_hash(stored: str) -> tuple[int, int, int, bytes, bytes]:
    """(n, r, p, salt, key) or ValueError saying what is wrong (never includes the hash itself)."""
    parts = stored.strip().split("$")
    if len(parts) != 6 or parts[0] != SCHEME:
        raise ValueError("要是 scrypt$n$r$p$salt$hash 六段（請用 hash-password 產生）")
    try:
        n, r, p = (int(x) for x in parts[1:4])
        salt = base64.b64decode(parts[4], validate=True)
        key = base64.b64decode(parts[5], validate=True)
    except ValueError:
        raise ValueError("數字或 base64 段落看不懂（請用 hash-password 重新產生）") from None
    if n < 2 or n > MAX_N or n & (n - 1):
        raise ValueError("n 要是 2 的次方，而且不超過 2^20")
    if not (1 <= r <= 32 and 1 <= p <= 16):
        raise ValueError("r 或 p 超出範圍")
    if len(salt) < 8 or len(key) != KEY_BYTES:
        raise ValueError("salt 或 hash 長度不對")
    return n, r, p, salt, key


def verify_password(password: str, stored: str) -> bool:
    n, r, p, salt, key = parse_hash(stored)
    return hmac.compare_digest(_derive(password, salt, n, r, p), key)


def new_pepper() -> str:
    return secrets.token_urlsafe(32)   # 43 characters
