"""Паролі (scrypt), серверні сесії, обмеження спроб входу."""
import hashlib
import hmac
import os
import re
import secrets
import threading
import time
from datetime import datetime, timedelta, timezone

SESSION_DAYS = int(os.getenv("SESSION_DAYS", "30"))
USERNAME_RE = re.compile(r"^[A-Za-z0-9_.-]{3,32}$")


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(dt: datetime) -> str:
    return dt.isoformat(timespec="seconds")


# ---------- паролі ----------
def validate_username(name: str) -> None:
    if not USERNAME_RE.fullmatch(name):
        raise ValueError("Логін: 3–32 символи, лише латиниця, цифри та . _ -")


def validate_password(pw: str) -> None:
    if len(pw) < 8:
        raise ValueError("Пароль має містити щонайменше 8 символів")
    if len(pw) > 128:
        raise ValueError("Пароль задовгий (максимум 128 символів)")


def hash_password(pw: str) -> str:
    salt = os.urandom(16)
    h = hashlib.scrypt(pw.encode(), salt=salt, n=2**14, r=8, p=1, dklen=32)
    return f"scrypt$16384$8$1${salt.hex()}${h.hex()}"


def verify_password(pw: str, stored: str) -> bool:
    try:
        _, n, r, p, salt, h = stored.split("$")
        calc = hashlib.scrypt(pw.encode(), salt=bytes.fromhex(salt),
                              n=int(n), r=int(r), p=int(p), dklen=len(h) // 2)
        return hmac.compare_digest(calc.hex(), h)
    except (ValueError, TypeError):
        return False


# фіктивний хеш: перевірка неіснуючого логіну займає стільки ж часу, що й справжнього
DUMMY_HASH = hash_password(secrets.token_hex(8))


# ---------- сесії ----------
def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def create_session(conn, user_id: int) -> str:
    token = secrets.token_urlsafe(32)
    now = _now()
    conn.execute(
        "INSERT INTO sessions(token_hash,user_id,created_at,expires_at) VALUES(?,?,?,?)",
        (_token_hash(token), user_id, _iso(now), _iso(now + timedelta(days=SESSION_DAYS))),
    )
    return token


def get_user_by_token(conn, token: str):
    row = conn.execute(
        "SELECT u.id, u.username FROM sessions s JOIN users u ON u.id = s.user_id "
        "WHERE s.token_hash = ? AND s.expires_at > ?",
        (_token_hash(token), _iso(_now())),
    ).fetchone()
    return dict(row) if row else None


def delete_session(conn, token: str) -> None:
    conn.execute("DELETE FROM sessions WHERE token_hash = ?", (_token_hash(token),))


def purge_expired(conn) -> None:
    conn.execute("DELETE FROM sessions WHERE expires_at <= ?", (_iso(_now()),))


# ---------- обмеження частоти ----------
class Limiter:
    """Лічильник подій у ковзному вікні (в пам'яті процесу)."""

    def __init__(self, window: int):
        self.window = window
        self._hits: dict[str, list[float]] = {}
        self._lock = threading.Lock()

    def _prune(self, key: str, t: float) -> list[float]:
        lst = [x for x in self._hits.get(key, []) if t - x < self.window]
        if lst:
            self._hits[key] = lst
        else:
            self._hits.pop(key, None)
        return lst

    def count(self, key: str) -> int:
        with self._lock:
            return len(self._prune(key, time.monotonic()))

    def hit(self, key: str) -> int:
        with self._lock:
            t = time.monotonic()
            lst = self._prune(key, t)
            lst.append(t)
            self._hits[key] = lst
            if len(self._hits) > 10000:
                for k in list(self._hits):
                    self._prune(k, t)
            return len(lst)

    def reset(self, key: str) -> None:
        with self._lock:
            self._hits.pop(key, None)
