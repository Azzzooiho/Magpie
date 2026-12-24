from __future__ import annotations

import sqlite3

DEFAULTS = {
    "steam_id": "", "steam_name": "", "country": "US", "currency": "USD",
    "stores": "", "check_hours": "6", "target_percent": "50", "min_discount": "20",
    "address": "", "use_discord": "1", "use_ntfy": "1",
    "quiet_from": "22", "quiet_to": "8", "daily_limit": "5", "digest_hour": "18",
    "show_adult": "0",
    "setup": "done",  # or the step to continue at; accounts from before the guided setup have done it
    "accept_library_drop": "", "accept_wishlist_drop": "",
}


def get(conn: sqlite3.Connection, user_id: int, key: str) -> str:
    row = conn.execute(
        "SELECT value FROM settings WHERE user_id = ? AND key = ?", (user_id, key)
    ).fetchone()
    return row["value"] if row else DEFAULTS[key]


def put(conn: sqlite3.Connection, user_id: int, key: str, value: str) -> None:
    if key not in DEFAULTS:
        raise KeyError(key)
    conn.execute("INSERT OR REPLACE INTO settings VALUES (?, ?, ?)", (user_id, key, value))
