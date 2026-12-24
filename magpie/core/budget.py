"""The monthly budget: what was spent, what's left, and the best way to use it. Explained in docs/budget.md."""
from __future__ import annotations

import sqlite3
import time
from dataclasses import dataclass, field

from magpie.core import deals, games, picks, settings, taste, watch
from magpie.core.money import Money
from magpie.core.watch import Watch

DAY = 86400
GOOD = 60                       # the deal score where "Good price" begins
MOST_GAMES, CONSIDERED = 5, 40
WEIGHT = {1: 3, 2: 2, 3: 1}     # by watchlist priority; a pick you never asked for counts as low
BARELY = 30                     # minutes: under this, a game isn't really started
SIMILAR, SEVERAL = 0.5, 3


@dataclass(frozen=True)
class State:
    month: str
    amount: Money | None        # None: no budget set
    spent: Money
    other: list[Money]          # spent in other currencies, never converted

    @property
    def left(self) -> Money | None:
        return self.amount - self.spent if self.amount else None

    @property
    def over(self) -> Money | None:
        left = self.left
        return Money(-left.minor, left.currency) if left and left.minor < 0 else None


@dataclass(frozen=True)
class Item:
    w: Watch
    v: deals.Verdict
    pick: bool
    weight: int
    alike: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class Plan:
    items: list[Item]
    total: Money
    left_after: Money
    missed: Item | None         # the best deal that isn't in the set
    why_missed: str             # too_dear: more than what's left; full: five is enough; missed: others are worth more


def month_of(moment: int) -> str:
    """By the server's clock, like everything else you see."""
    return time.strftime("%Y-%m", time.localtime(moment))


def set_amount(conn: sqlite3.Connection, user_id: int, amount: Money | None, now: int) -> None:
    """From this month on. Earlier months keep the budget they had."""
    currency = amount.currency if amount else settings.get(conn, user_id, "currency")
    conn.execute("INSERT OR REPLACE INTO budgets VALUES (?, ?, ?, ?)",
                 (user_id, month_of(now), amount.minor if amount else None, currency))


def amount_for(conn: sqlite3.Connection, user_id: int, month: str) -> Money | None:
    row = conn.execute("SELECT minor, currency FROM budgets WHERE user_id = ? AND month <= ? ORDER BY month DESC LIMIT 1",
                       (user_id, month)).fetchone()
    if not row or row["minor"] is None or row["currency"] != settings.get(conn, user_id, "currency"):
        return None
    return Money(row["minor"], row["currency"])


def _state(conn, user_id: int, month: str, bought: list[sqlite3.Row]) -> State:
    currency, sums = settings.get(conn, user_id, "currency"), {}
    for p in bought:
        sums[p["currency"]] = sums.get(p["currency"], 0) + p["minor"]
    return State(month, amount_for(conn, user_id, month), Money(sums.pop(currency, 0), currency),
                 [Money(m, c) for c, m in sorted(sums.items())])


def months(conn: sqlite3.Connection, user_id: int, now: int) -> list[tuple[State, list[sqlite3.Row]]]:
    """This month first, then every earlier month with a purchase."""
    grouped: dict[str, list] = {month_of(now): []}
    for p in conn.execute("SELECT * FROM purchases WHERE user_id = ? ORDER BY bought_at DESC, id DESC", (user_id,)):
        grouped.setdefault(month_of(p["bought_at"]), []).append(p)
    return [(_state(conn, user_id, m, grouped[m]), grouped[m]) for m in sorted(grouped, reverse=True)]


def state(conn: sqlite3.Connection, user_id: int, now: int) -> State:
    month = month_of(now)
    rows = conn.execute("SELECT * FROM purchases WHERE user_id = ? AND bought_at > ?", (user_id, now - 32 * DAY))
    return _state(conn, user_id, month, [p for p in rows if month_of(p["bought_at"]) == month])


def log(conn: sqlite3.Connection, user_id: int, game_id: int | None, title: str, store: str, paid: Money,
        bought_at: int, now: int) -> int:
    """Remember a purchase. A game Magpie knows also moves to your games, which stops its alerts."""
    twice = conn.execute(
        "SELECT id FROM purchases WHERE user_id = ? AND game_id IS ? AND title = ? AND minor = ? AND currency = ? "
        "AND created_at > ?", (user_id, game_id, title, paid.minor, paid.currency, now - 60)).fetchone()
    if twice:  # the button was pressed twice
        return twice["id"]
    moved = 0
    if game_id is not None and not conn.execute(
        "SELECT 1 FROM library WHERE user_id = ? AND game_id = ?", (user_id, game_id)
    ).fetchone():
        conn.execute("INSERT INTO library (user_id, game_id, source, added_at) VALUES (?, ?, 'manual', ?)",
                     (user_id, game_id, now))
        games.stop_watching_owned(conn, user_id, now)
        moved = 1
    return conn.execute(
        "INSERT INTO purchases (user_id, game_id, title, store, minor, currency, bought_at, created_at, moved) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (user_id, game_id, title, store, paid.minor, paid.currency, bought_at, now, moved)).lastrowid


def undo(conn: sqlite3.Connection, user_id: int, purchase_id: int, now: int) -> None:
    p = conn.execute("SELECT * FROM purchases WHERE user_id = ? AND id = ?", (user_id, purchase_id)).fetchone()
    if not p:
        return
    conn.execute("DELETE FROM purchases WHERE id = ?", (purchase_id,))
    if p["moved"] and p["game_id"] is not None:
        games.remove_owned_by_hand(conn, user_id, p["game_id"], now)


# --- best use of what's left ----------------------------------------------------------------------------


def best_set(options: list[tuple[int, int]], room: int, most: int = MOST_GAMES) -> tuple[int, ...]:
    """Which (cost, value) pairs give the most value within `room`, using at most `most` of them.
    Exact, not a guess: for every number of games and every total value it keeps the cheapest way there."""
    ways: dict[tuple[int, int], tuple[int, tuple[int, ...]]] = {(0, 0): (0, ())}
    for i, (cost, value) in enumerate(options):
        for (count, worth), (spent, chosen) in list(ways.items()):
            key, total = (count + 1, worth + value), spent + cost
            if count < most and total <= room and (key not in ways or total < ways[key][0]):
                ways[key] = (total, (*chosen, i))
    # Most value first, then the cheaper way, then fewer games.
    return min(ways.items(), key=lambda way: (-way[0][1], way[1][0], way[0][0]))[1][1]


def options(conn: sqlite3.Connection, user_id: int, now: int) -> list[Item]:
    """Every deal worth taking today: watched games, and today's picks."""
    found = []
    for w in watch.overview(conn, user_id, now):
        if w.best and w.best.discount and w.best.price.minor and not w.muted and not w.snoozed:
            v = deals.judge(conn, user_id, w, now)
            found.append((w, v, False, WEIGHT[w.priority]))
    for p in picks.pick(conn, user_id, now, remember=False):
        if p.action == "buy" and p.w.best.discount and p.w.best.price.minor:
            found.append((p.w, p.v, True, WEIGHT[3]))
    items = [Item(w, v, pick, weight * (v.score.value - GOOD + 1))
             for w, v, pick, weight in found if v.score.value >= GOOD]
    items.sort(key=lambda i: (-i.weight, i.w.best.price.minor, i.w.game["id"]))
    return items[:CONSIDERED]


def plan(conn: sqlite3.Connection, user_id: int, left: Money, now: int) -> Plan:
    found = options(conn, user_id, now)
    chosen = set(best_set([(i.w.best.price.minor, i.weight) for i in found], max(0, left.minor)))
    items = [Item(i.w, i.v, i.pick, i.weight, unplayed_like(conn, user_id, i.w.game["id"]))
             for n, i in enumerate(found) if n in chosen]
    total = Money(sum(i.w.best.price.minor for i in items), left.currency)
    missed = next((i for n, i in enumerate(found) if n not in chosen), None)
    why = ""
    if missed:
        price = missed.w.best.price
        why = "too_dear" if left < price else "full" if price <= left - total else "missed"
    return Plan(items, total, left - total, missed, why)


def unplayed_like(conn: sqlite3.Connection, user_id: int, game_id: int) -> list[str]:
    """Games you own, know the playtime of, never really started, and that are much like this one.
    Empty unless there are several: one or two is no reason to say anything."""
    idf = taste.load(conn, user_id).idf
    this = taste.vector(taste.tags_of(conn, game_id), idf)
    if not this:
        return []
    marks = ",".join("?" * len(taste.OTHER_KINDS))
    found = []
    for r in conn.execute(
        "SELECT g.id, g.title FROM library l JOIN games g ON g.id = l.game_id WHERE l.user_id = ? AND g.id != ? "
        f"AND l.missing_since IS NULL AND g.kind NOT IN ({marks}) GROUP BY g.id "
        "HAVING max(l.minutes_total) < ?", (user_id, game_id, *taste.OTHER_KINDS, BARELY)
    ).fetchall():
        near = taste.alike(this, taste.vector(taste.tags_of(conn, r["id"]), idf))
        if near >= SIMILAR:
            found.append((-near, r["title"]))
    return [title for _, title in sorted(found)] if len(found) >= SEVERAL else []
