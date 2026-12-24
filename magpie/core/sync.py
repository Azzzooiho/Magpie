"""Bringing the Steam library and wishlist in, without ever losing anything by accident.

All network calls happen first. Then everything is saved in one transaction, so a crash or a
failed call halfway leaves the previous data untouched.
"""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass, field

from magpie.core import games, settings
from magpie.db import transaction
from magpie.sources.base import LibrarySource, SourceError, StoreDataSource, StoreGame

DETAILS_AGE = 7 * 86400


@dataclass
class SyncReport:
    outcome: str = "ok"  # ok, partial, stopped
    message: str = "sync.done"
    args: dict = field(default_factory=dict)
    detail: str = ""
    retry: bool = False  # something failed on the way: come back sooner than usual
    again_at: int | None = None  # the earliest moment worth coming back


def suspicious_drop(before: int, now: int) -> bool:
    """More than half of at least six games gone at once is more likely a fault than a clear-out."""
    return before >= 6 and now * 2 < before


def _count(conn, table: str, user_id: int, extra: str) -> int:
    return conn.execute(
        f"SELECT count(*) FROM {table} WHERE user_id = ? AND source = 'steam' AND {extra}", (user_id,)
    ).fetchone()[0]


def run_sync(
    conn: sqlite3.Connection, user_id: int, steam: LibrarySource, store: StoreDataSource, now: int
) -> SyncReport:
    steam_id = settings.get(conn, user_id, "steam_id")
    if not steam_id:
        return SyncReport("stopped", "sync.no_profile")

    profile = steam.find_profile(steam_id)
    if not profile.is_public:
        return SyncReport("stopped", "sync.private_profile")

    problems: list[str] = []
    owned = steam.owned(steam_id)
    if owned is None:
        problems.append("sync.library_hidden")
    elif suspicious_drop(before := _count(conn, "library", user_id, "missing_since IS NULL"), len(owned)):
        if settings.get(conn, user_id, "accept_library_drop") != str(len(owned)):
            return SyncReport(
                "stopped", "sync.library_shrank", {"before": before, "now": len(owned)}
            )
    wishes = steam.wishlist(steam_id)
    if wishes is None:
        if _count(conn, "watchlist", user_id, "state = 'watching'"):
            problems.append("sync.wishlist_hidden")
    elif suspicious_drop(
        before := _count(conn, "watchlist", user_id, "state = 'watching'"), len(wishes)
    ):
        if settings.get(conn, user_id, "accept_wishlist_drop") != str(len(wishes)):
            return SyncReport(
                "stopped", "sync.wishlist_shrank", {"before": before, "now": len(wishes)}
            )

    titles = {g.app_id: g.title for g in owned or []}
    wanted = set(titles) | {w.app_id for w in wishes or []}
    stale = _needing_details(conn, wanted, now)
    details: dict[int, StoreGame] = {}
    tag_names: dict[int, str] = {}
    store_ok, detail = True, ""
    try:
        details = store.details(stale) if stale else {}
        tag_names = store.tag_names()
    except SourceError as exc:
        store_ok, detail = False, f"{exc.source}: {exc}"
        problems.append("sync.store_unavailable")

    with transaction(conn):
        if tag_names:
            conn.executemany("INSERT OR REPLACE INTO tags VALUES (?, ?)", tag_names.items())
        ids: dict[int, int] = {}
        for app_id in sorted(wanted):
            info = details.get(app_id)
            title = info.title if info else titles.get(app_id, f"Steam app {app_id}")
            ids[app_id] = game_id = games.ensure_game(conn, app_id, title, now)
            if info:
                games.save_details(conn, game_id, info, now)
                games.settle(conn, user_id, game_id, now, games.REASON_NO_PAGE)
                if info.kind == "unknown":
                    games.flag(conn, user_id, game_id, games.REASON_UNKNOWN_KIND, now)
            elif store_ok and app_id in stale:
                # Steam answered, but has no page for this one: removed from sale, or never public.
                conn.execute(
                    "UPDATE games SET release_state = 'delisted', details_checked_at = ? WHERE id = ?",
                    (now, game_id),
                )
                games.flag(conn, user_id, game_id, games.REASON_NO_PAGE, now)
        if owned is not None:
            _save_library(conn, user_id, owned, ids, now)
        if wishes is not None:
            _save_wishlist(conn, user_id, wishes, ids, now)
        moved = games.stop_watching_owned(conn, user_id, now)
        settings.put(conn, user_id, "steam_name", profile.name)
        for key in ("accept_library_drop", "accept_wishlist_drop"):
            settings.put(conn, user_id, key, "")

    args = {
        "owned": _count(conn, "library", user_id, "missing_since IS NULL"),
        "wished": _count(conn, "watchlist", user_id, "state = 'watching'"),
        "moved": moved,
    }
    if problems:
        return SyncReport("partial", problems[0], args, "; ".join(filter(None, [*problems[1:], detail])))
    if wishes is None:
        # Nothing was ever seen here, so it may simply be empty. Say so instead of claiming either.
        return SyncReport("ok", "sync.done_no_wishlist", args)
    return SyncReport("ok", "sync.done", args)


def _needing_details(conn, app_ids: set[int], now: int) -> list[int]:
    known = {
        int(r["external_id"])
        for r in conn.execute(
            "SELECT e.external_id FROM external_ids e JOIN games g ON g.id = e.game_id "
            "WHERE e.source = 'steam' AND g.details_checked_at > ?", (now - DETAILS_AGE,)
        )
    }
    return sorted(app_ids - known)


def _save_library(conn, user_id, owned, ids, now) -> None:
    for g in owned:
        conn.execute(
            """INSERT INTO library (user_id, game_id, source, minutes_total, minutes_recent,
                 last_played, added_at) VALUES (?, ?, 'steam', ?, ?, ?, ?)
               ON CONFLICT(user_id, game_id, source) DO UPDATE SET
                 minutes_total = excluded.minutes_total, minutes_recent = excluded.minutes_recent,
                 last_played = excluded.last_played, missing_since = NULL""",
            (user_id, ids[g.app_id], g.minutes_total, g.minutes_recent, g.last_played, now),
        )
    # Games Steam no longer lists (a refund, an ended free weekend) are marked, never deleted.
    present = {ids[g.app_id] for g in owned}
    for row in conn.execute(
        "SELECT game_id FROM library WHERE user_id = ? AND source = 'steam' AND missing_since IS NULL",
        (user_id,),
    ).fetchall():
        if row["game_id"] not in present:
            conn.execute(
                "UPDATE library SET missing_since = ? WHERE user_id = ? AND game_id = ? "
                "AND source = 'steam'", (now, user_id, row["game_id"]),
            )


def _save_wishlist(conn, user_id, wishes, ids, now) -> None:
    for w in wishes:
        conn.execute(
            """INSERT INTO watchlist (user_id, game_id, source, steam_priority, added_at,
                 state_changed_at) VALUES (?, ?, 'steam', ?, ?, ?)
               ON CONFLICT(user_id, game_id, source) DO UPDATE SET
                 steam_priority = excluded.steam_priority,
                 state_changed_at = CASE WHEN state = 'removed' THEN excluded.state_changed_at
                                    ELSE state_changed_at END,
                 state = CASE WHEN state = 'removed' THEN 'watching' ELSE state END""",
            (user_id, ids[w.app_id], w.priority, w.added_at or now, now),
        )
    present = {ids[w.app_id] for w in wishes}
    for row in conn.execute(
        "SELECT game_id FROM watchlist WHERE user_id = ? AND source = 'steam' AND state = 'watching'",
        (user_id,),
    ).fetchall():
        if row["game_id"] not in present:
            conn.execute(
                "UPDATE watchlist SET state = 'removed', state_changed_at = ? WHERE user_id = ? "
                "AND game_id = ? AND source = 'steam'", (now, user_id, row["game_id"]),
            )
