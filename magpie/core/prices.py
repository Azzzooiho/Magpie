"""Checking prices, and saving a record only when something changes."""
from __future__ import annotations

import sqlite3

from magpie.core import settings
from magpie.core.sync import SyncReport
from magpie.db import transaction
from magpie.sources.base import PriceAnswer, PriceSource, SourceError, StorePrice

CHUNK = 25
GAP = 3 * 86400       # not checked for this long: the history shows a hole, not a guess
MISSES = 2            # a store must be absent twice before its offer counts as ended
KEY_AGE = 30 * 86400
STEAM_FRESH = 86400
SHOWN = 2 * 86400     # a pick nobody has looked at since needs no price
MANUAL_REST = 600     # "Check now" leaves anything checked in the last ten minutes alone


def interval(conn: sqlite3.Connection) -> int:
    """The shortest interval any account asked for."""
    hours = [int(settings.get(conn, u["id"], "check_hours")) for u in conn.execute("SELECT id FROM users")]
    return min(hours, default=6) * 3600


def ask_recheck(conn: sqlite3.Connection, now: int) -> None:
    conn.execute("UPDATE price_checks SET recheck = 1 WHERE checked_at < ?", (now - MANUAL_REST,))


def _due(conn: sqlite3.Connection, source: str, now: int, age: int) -> dict[int, int]:
    """Watched games, and picks shown lately, that this source should be asked about: Steam app ID to game ID."""
    rows = conn.execute(
        """SELECT DISTINCT g.id, e.external_id FROM (
             SELECT game_id FROM watchlist WHERE state = 'watching' UNION
             SELECT game_id FROM (SELECT game_id FROM pick_seen WHERE last_at > :shown ORDER BY last_at DESC LIMIT 40)) w
           JOIN games g ON g.id = w.game_id
           JOIN external_ids e ON e.game_id = g.id AND e.source = 'steam'
           LEFT JOIN price_checks c ON c.game_id = g.id AND c.source = :source
           WHERE (c.checked_at IS NULL OR c.recheck OR c.checked_at <= :old
             OR EXISTS (SELECT 1 FROM price_state s WHERE s.game_id = g.id AND s.source = :source
                          AND s.available AND s.ends_at <= :now AND s.checked_at < s.ends_at))
           ORDER BY g.id""",
        {"source": source, "old": now - age, "now": now, "shown": now - SHOWN},
    )
    return {int(r["external_id"]): r["id"] for r in rows}


def run_prices(conn: sqlite3.Connection, sources: list[PriceSource], now: int) -> SyncReport:
    """Steam comes first in `sources`: its own price beats a second-hand copy of it."""
    # Half the interval: a retry soon after a partial failure skips what already worked.
    age, checked, problems = interval(conn) // 2, set(), []
    for source in sources:
        due = _due(conn, source.name, now, age)
        apps = sorted(due)
        try:
            for start in range(0, len(apps), CHUNK):
                chunk = apps[start : start + CHUNK]
                answers = source.prices(chunk)
                with transaction(conn):
                    for app_id in chunk:
                        game_id = due[app_id]
                        if app_id in answers:
                            save_answer(conn, game_id, source.name, answers[app_id], now)
                        conn.execute(
                            "INSERT OR REPLACE INTO price_checks (game_id, source, checked_at) "
                            "VALUES (?, ?, ?)", (game_id, source.name, now),
                        )
                        checked.add(game_id)
                    wake_snoozed(conn, now)
                if hasattr(source, "gives_steam_key"):
                    _learn_steam_keys(conn, source, {a: due[a] for a in chunk if a in answers}, answers, now)
        except SourceError as exc:
            problems.append(exc)
    if problems and not checked:
        raise problems[0]
    if problems:
        first = problems[0]
        return SyncReport("partial", "prices.partial", {"source": first.source, "n": len(checked)},
                          f"{first.code}: {first}", retry=True, again_at=first.retry_at)
    ending = conn.execute(
        "SELECT min(s.ends_at) FROM price_state s JOIN watchlist w ON w.game_id = s.game_id "
        "AND w.state = 'watching' WHERE s.available AND s.ends_at > ?", (now,)
    ).fetchone()[0]
    return SyncReport("ok", "prices.done" if checked else "prices.nothing_due", {"n": len(checked)},
                      again_at=ending + 300 if ending else None)


def save_answer(conn: sqlite3.Connection, game_id: int, source: str, answer: PriceAnswer, now: int) -> None:
    if answer.listing:
        conn.execute(
            "UPDATE games SET release_state = ?, release_date = ?, is_free = ?, release_precision = ? "
            "WHERE id = ?",
            (answer.listing.release_state, answer.listing.release_date, answer.listing.is_free,
             answer.listing.precision, game_id),
        )
    cheapest: dict[str, StorePrice] = {}
    for offer in answer.offers:
        if offer.store not in cheapest or offer.price < cheapest[offer.store].price:
            cheapest[offer.store] = offer
    if source != "steam_store" and "Steam" in cheapest and conn.execute(
        "SELECT 1 FROM price_checks WHERE game_id = ? AND source = 'steam_store' AND checked_at > ?",
        (game_id, now - STEAM_FRESH),
    ).fetchone():
        del cheapest["Steam"]
    for offer in cheapest.values():
        _save_offer(conn, game_id, source, offer, now)
    for row in conn.execute(
        "SELECT * FROM price_state WHERE game_id = ? AND source = ? AND available", (game_id, source)
    ).fetchall():
        if row["store"] in cheapest:
            continue
        ended = row["misses"] + 1 >= MISSES
        conn.execute(
            "UPDATE price_state SET misses = misses + 1, available = ? WHERE game_id = ? AND store = ?",
            (not ended, game_id, row["store"]),
        )
        if ended:
            _record(conn, game_id, row["store"], "ended", None, None, row["currency"], now)
    if answer.low:
        conn.execute(
            "INSERT INTO price_facts (game_id, low_minor, low_currency, low_at, low_seen_at) "
            "VALUES (?, ?, ?, ?, ?) ON CONFLICT(game_id) DO UPDATE SET "
            "low_prev_minor = CASE WHEN low_minor = excluded.low_minor THEN low_prev_minor ELSE low_minor END, "
            "low_seen_at = CASE WHEN low_minor = excluded.low_minor THEN low_seen_at ELSE excluded.low_seen_at END, "
            "low_minor = excluded.low_minor, low_currency = excluded.low_currency, low_at = excluded.low_at",
            (game_id, answer.low.price.minor, answer.low.price.currency, answer.low.at, now),
        )


def _save_offer(conn, game_id: int, source: str, offer: StorePrice, now: int) -> None:
    old = conn.execute(
        "SELECT * FROM price_state WHERE game_id = ? AND store = ?", (game_id, offer.store)
    ).fetchone()
    price, regular = offer.price, offer.regular
    if regular and regular < price:  # a store's "regular price" below its price means nothing
        regular = price
    values = (price.minor, regular.minor if regular else None, price.currency)
    if old and old["available"] and old["checked_at"] < now - GAP:
        _record(conn, game_id, offer.store, "unwatched", None, None, old["currency"],
                old["checked_at"] + 1)
    same = (old and old["available"] and old["checked_at"] >= now - GAP
            and (old["minor"], old["regular_minor"], old["currency"]) == values)
    if not same:
        _record(conn, game_id, offer.store, "offer", *values, now)
    conn.execute(
        "INSERT OR REPLACE INTO price_state (game_id, store, source, available, minor, regular_minor, "
        "currency, link, ends_at, since, checked_at) VALUES (?, ?, ?, 1, ?, ?, ?, ?, ?, ?, ?)",
        (game_id, offer.store, source, *values, offer.link, offer.ends_at,
         old["since"] if same else now, now),
    )


def _record(conn, game_id, store, state, minor, regular, currency, at) -> None:
    conn.execute(
        "INSERT INTO price_changes (game_id, store, state, minor, regular_minor, currency, at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)", (game_id, store, state, minor, regular, currency, at),
    )


def _learn_steam_keys(conn, source, ids: dict[int, int], answers: dict[int, PriceAnswer], now: int) -> None:
    """Once a month per game, and only where a key shop actually sells it."""
    from magpie.sources.cheapshark import OWN_PLATFORM

    for app_id, game_id in ids.items():
        offer = next((o for o in answers[app_id].offers if o.store not in OWN_PLATFORM), None)
        known = conn.execute(
            "SELECT steam_key_checked_at FROM price_facts WHERE game_id = ?", (game_id,)
        ).fetchone()
        if not offer or (known and (known[0] or 0) > now - KEY_AGE):
            continue
        answer = source.gives_steam_key(offer)
        conn.execute(
            "INSERT INTO price_facts (game_id, steam_key, steam_key_checked_at) VALUES (?, ?, ?) "
            "ON CONFLICT(game_id) DO UPDATE SET steam_key = excluded.steam_key, "
            "steam_key_checked_at = excluded.steam_key_checked_at", (game_id, answer, now),
        )


def wake_snoozed(conn: sqlite3.Connection, now: int) -> None:
    """A snooze ends once the sale it hid is over (price up by a tenth) or beaten (any drop)."""
    from magpie.core.watch import load

    for row in conn.execute(
        "SELECT user_id, game_id, snoozed_minor FROM watch_settings WHERE snoozed_minor IS NOT NULL"
    ).fetchall():
        best = load(conn, row["user_id"], row["game_id"], now).best
        was = row["snoozed_minor"]
        if not best or best.price.minor < was or best.price.minor * 10 >= was * 11:
            conn.execute(
                "UPDATE watch_settings SET snoozed_minor = NULL WHERE user_id = ? AND game_id = ?",
                (row["user_id"], row["game_id"]),
            )


