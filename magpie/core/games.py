"""Saving and reading games, whatever source they came from."""
from __future__ import annotations

import sqlite3

from magpie.sources.base import StoreGame

STEAM = "steam"
REASON_NO_PAGE = "no_store_page"
REASON_UNKNOWN_KIND = "unknown_kind"


def find_by_app(conn: sqlite3.Connection, app_id: int) -> int | None:
    row = conn.execute(
        "SELECT game_id FROM external_ids WHERE source = ? AND external_id = ?", (STEAM, str(app_id))
    ).fetchone()
    return row["game_id"] if row else None


def ensure_game(conn: sqlite3.Connection, app_id: int, title: str, now: int) -> int:
    """The game for a Steam app ID, created with only its title if it is new."""
    game_id = find_by_app(conn, app_id)
    if game_id is None:
        game_id = conn.execute(
            "INSERT INTO games (title, created_at) VALUES (?, ?)", (title, now)
        ).lastrowid
        conn.execute("INSERT INTO external_ids VALUES (?, ?, ?)", (STEAM, str(app_id), game_id))
    return game_id


def save_details(conn: sqlite3.Connection, game_id: int, info: StoreGame, now: int) -> None:
    conn.execute(
        """UPDATE games SET title = ?, kind = CASE WHEN kind_set_by_user THEN kind ELSE ? END,
             edition = ?, release_state = ?, release_date = ?, is_free = ?, is_early_access = ?,
             is_adult = ?, developer = ?, publisher = ?, description = ?, cover = ?, linux = ?,
             deck_level = ?, player_modes = ?, parent_app = ?, details_checked_at = ?
           WHERE id = ?""",
        (
            info.title, info.kind, info.edition, info.release_state, info.release_date, info.is_free,
            info.is_early_access, info.is_adult, info.developer, info.publisher, info.description,
            info.cover, info.linux, info.deck_level, ",".join(map(str, info.player_modes)),
            str(info.parent_app) if info.parent_app else None, now, game_id,
        ),
    )
    if info.tags:
        conn.execute("DELETE FROM game_tags WHERE game_id = ?", (game_id,))
        conn.executemany(
            "INSERT INTO game_tags VALUES (?, ?, ?)", [(game_id, t, w) for t, w in info.tags.items()]
        )
    if info.review_total:
        conn.execute(
            "INSERT OR REPLACE INTO reviews VALUES (?, ?, ?, ?)",
            (game_id, info.review_percent, info.review_total, now),
        )


def flag(conn: sqlite3.Connection, user_id: int, game_id: int, reason: str, now: int) -> None:
    """Put a game on the "Needs a look" list, once. A settled question isn't asked again."""
    conn.execute(
        "INSERT OR IGNORE INTO match_issues (user_id, game_id, reason, created_at) VALUES (?, ?, ?, ?)",
        (user_id, game_id, reason, now),
    )


def settle(conn: sqlite3.Connection, user_id: int, game_id: int, now: int, reason: str = "") -> None:
    conn.execute(
        "UPDATE match_issues SET resolved_at = ? WHERE user_id = ? AND game_id = ? "
        "AND resolved_at IS NULL AND (? = '' OR reason = ?)",
        (now, user_id, game_id, reason, reason),
    )


def set_kind(conn: sqlite3.Connection, user_id: int, game_id: int, kind: str, now: int) -> None:
    conn.execute("UPDATE games SET kind = ?, kind_set_by_user = 1 WHERE id = ?", (kind, game_id))
    settle(conn, user_id, game_id, now)


def add_owned_by_hand(conn: sqlite3.Connection, user_id: int, info: StoreGame, now: int) -> int:
    game_id = ensure_game(conn, info.app_id, info.title, now)
    save_details(conn, game_id, info, now)
    conn.execute(
        "INSERT OR IGNORE INTO library (user_id, game_id, source, added_at) VALUES (?, ?, 'manual', ?)",
        (user_id, game_id, now),
    )
    stop_watching_owned(conn, user_id, now)
    return game_id


def remove_owned_by_hand(conn: sqlite3.Connection, user_id: int, game_id: int, now: int) -> None:
    conn.execute(
        "DELETE FROM library WHERE user_id = ? AND game_id = ? AND source = 'manual'",
        (user_id, game_id),
    )
    # If it was only "owned" because of that entry, go back to watching it.
    conn.execute(
        "UPDATE watchlist SET state = 'watching', state_changed_at = ? WHERE user_id = ? "
        "AND game_id = ? AND state = 'owned' AND NOT EXISTS "
        "(SELECT 1 FROM library l WHERE l.user_id = watchlist.user_id AND l.game_id = watchlist.game_id)",
        (now, user_id, game_id),
    )


def stop_watching_owned(conn: sqlite3.Connection, user_id: int, now: int) -> int:
    return conn.execute(
        "UPDATE watchlist SET state = 'owned', state_changed_at = ? WHERE user_id = ? "
        "AND state = 'watching' AND game_id IN (SELECT game_id FROM library WHERE user_id = ?)",
        (now, user_id, user_id),
    ).rowcount
