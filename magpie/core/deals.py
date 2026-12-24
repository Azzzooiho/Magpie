"""Judging one watched game's best offer: gathers the facts and hands them to the deal score."""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass

from magpie.core import deal_score, taste
from magpie.core.money import Money
from magpie.core.watch import Watch

DAY = 86400
LOW_NEEDS = 30 * DAY  # our own record means little before this


@dataclass(frozen=True)
class Verdict:
    score: deal_score.Score
    fit: taste.Fit | None


def fit_for(conn: sqlite3.Connection, user_id: int, game_id: int) -> taste.Fit | None:
    return taste.load(conn, user_id).fit(taste.tags_of(conn, game_id), game_id)


def usual_regular(conn: sqlite3.Connection, game_id: int, store: str, currency: str, now: int) -> Money | None:
    """The regular price that applied for more than half of the last 90 days, if we watched that long.
    Steam's is used when known, because it is the publisher's own."""
    start = now - 90 * DAY
    for name in dict.fromkeys(("Steam", store)):
        held: dict[int, int] = {}
        current, at = None, start
        for r in conn.execute(
            "SELECT state, regular_minor, minor, at FROM price_changes WHERE game_id = ? AND store = ? "
            "AND currency = ? ORDER BY at, id", (game_id, name, currency)
        ):
            when = max(start, r["at"])
            if current is not None:
                held[current] = held.get(current, 0) + when - at
            at = when
            current = (r["regular_minor"] or r["minor"]) if r["state"] == "offer" else None
        if current is not None:
            held[current] = held.get(current, 0) + now - at
        if held:
            regular, seconds = max(held.items(), key=lambda pair: pair[1])
            if seconds > 45 * DAY:
                return Money(regular, currency)
    return None


def judge(conn: sqlite3.Connection, user_id: int, w: Watch, now: int, before_taste: bool = False,
          fit: taste.Fit | None = None) -> Verdict | None:
    """`before_taste`: the deal alone, for rankings that weigh taste themselves."""
    if not w.best:
        return None
    price, currency = w.best.price, w.best.price.currency
    if before_taste:
        fit = taste.Fit(100, ())
    fit = fit or fit_for(conn, user_id, w.game["id"])
    return Verdict(deal_score.score(
        price, w.best.regular, usual_regular(conn, w.game["id"], w.best.store, currency, now),
        w.low.price if w.low else None, bool(w.low and w.low.all_time),
        (now - w.since) // DAY if w.since else 0, w.target if w.own_target else None,
        fit.percent if fit else None, w.watching,
    ), fit)


def record(conn: sqlite3.Connection, w: Watch, now: int) -> tuple[str, Money] | None:
    """("new_low", the old record) or ("matched_low", the record), or None.

    "New" is only claimed when we know what the record was before this price appeared."""
    if not w.best:
        return None
    price, currency, game_id = w.best.price, w.best.price.currency, w.game["id"]
    since = conn.execute(
        "SELECT since FROM price_state WHERE game_id = ? AND store = ?", (game_id, w.best.store)
    ).fetchone()[0]
    own = conn.execute(
        "SELECT min(minor) FROM price_changes WHERE game_id = ? AND state = 'offer' AND currency = ? "
        "AND at < ?", (game_id, currency, since)
    ).fetchone()[0]
    fact = conn.execute(
        "SELECT * FROM price_facts WHERE game_id = ? AND low_currency = ?", (game_id, currency)
    ).fetchone()
    before = [own] if own is not None else []
    if fact and fact["low_minor"] is not None:
        # The source may already have written this very price into its record: then use the one before.
        just_set = (fact["low_minor"] == price.minor and fact["low_prev_minor"] is not None
                    and fact["low_seen_at"] >= since - DAY)
        before.append(fact["low_prev_minor"] if just_set else fact["low_minor"])
    elif not w.since or now - w.since < LOW_NEEDS:
        return None
    if not before:
        return None
    old = Money(min(before), currency)
    if price < old:
        return "new_low", old
    return ("matched_low", old) if price == old and w.best.discount else None
