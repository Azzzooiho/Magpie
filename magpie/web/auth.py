"""Accounts, sessions and login limits. Standard library only."""
from __future__ import annotations

import base64
import hashlib
import hmac
import ipaddress
import secrets
import sqlite3
import threading

SESSION_LIFE = 60 * 86400
WINDOW = 15 * 60
MAX_FAILURES = 5          # per address, per window
MAX_FAILURES_TOTAL = 30   # from everywhere, per window
MIN_PASSWORD = 10
COOKIE = "magpie_session"
_N, _R, _P = 2**15, 8, 1
_one_at_a_time = threading.Lock()  # each check needs 32 MB, so never run several at once
TAILSCALE = ipaddress.ip_network("100.64.0.0/10")


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    with _one_at_a_time:
        digest = hashlib.scrypt(password.encode(), salt=salt, n=_N, r=_R, p=_P, maxmem=2**26)
    return f"scrypt${_N}${_R}${_P}${base64.b64encode(salt).decode()}${base64.b64encode(digest).decode()}"


def check_password(password: str, stored: str) -> bool:
    _, n, r, p, salt, digest = stored.split("$")
    with _one_at_a_time:
        actual = hashlib.scrypt(
            password.encode(), salt=base64.b64decode(salt), n=int(n), r=int(r), p=int(p), maxmem=2**26
        )
    return hmac.compare_digest(actual, base64.b64decode(digest))


_DUMMY = hash_password(secrets.token_hex(8))


def _digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def too_many_attempts(conn: sqlite3.Connection, address: str, now: int) -> bool:
    here, everywhere = conn.execute(
        "SELECT coalesce(sum(address = ?), 0), count(*) FROM login_attempts WHERE at > ?",
        (address, now - WINDOW),
    ).fetchone()
    return here >= MAX_FAILURES or everywhere >= MAX_FAILURES_TOTAL


def log_in(conn: sqlite3.Connection, name: str, password: str, address: str, now: int) -> str | None:
    user = conn.execute("SELECT id, password_hash FROM users WHERE name = ?", (name.strip(),)).fetchone()
    # Always do the slow check, so timing doesn't reveal whether the name exists.
    good = check_password(password, user["password_hash"] if user else _DUMMY)
    if not (user and good):
        conn.execute("INSERT INTO login_attempts (address, at) VALUES (?, ?)", (address, now))
        return None
    conn.execute("DELETE FROM login_attempts WHERE address = ?", (address,))
    return new_session(conn, user["id"], now)


def new_session(conn: sqlite3.Connection, user_id: int, now: int) -> str:
    token = secrets.token_urlsafe(32)
    conn.execute(
        "INSERT INTO sessions VALUES (?, ?, ?, ?)", (_digest(token), user_id, now, now + SESSION_LIFE)
    )
    return token


def user_for(conn: sqlite3.Connection, token: str | None, now: int) -> sqlite3.Row | None:
    if not token:
        return None
    return conn.execute(
        "SELECT u.id, u.name FROM sessions s JOIN users u ON u.id = s.user_id "
        "WHERE s.token_hash = ? AND s.expires_at > ?", (_digest(token), now),
    ).fetchone()


def log_out(conn: sqlite3.Connection, token: str) -> None:
    conn.execute("DELETE FROM sessions WHERE token_hash = ?", (_digest(token),))


def set_password(conn: sqlite3.Connection, user_id: int, password: str) -> None:
    """Changing the password signs every device out."""
    conn.execute("UPDATE users SET password_hash = ? WHERE id = ?", (hash_password(password), user_id))
    conn.execute("DELETE FROM sessions WHERE user_id = ?", (user_id,))


def is_local_address(address: str) -> bool:
    """This machine, the home network, or Tailscale."""
    try:
        ip = ipaddress.ip_address(address.split("%")[0])
    except ValueError:
        return False
    ip = getattr(ip, "ipv4_mapped", None) or ip
    return ip.is_loopback or ip.is_private or ip.is_link_local or (ip.version == 4 and ip in TAILSCALE)
