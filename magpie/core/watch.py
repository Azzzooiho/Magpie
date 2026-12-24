"""The watchlist: what to watch, on which terms, and how today's price compares."""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass

from magpie.core import games, settings
from magpie.core.money import Money
from magpie.core.prices import GAP
from magpie.sources.base import StoreGame
from magpie.sources.cheapshark import OWN_PLATFORM, STORES

ALL_STORES = tuple(sorted(STORES.values(), key=str.lower))


@dataclass(frozen=True)
class Offer:
    store: str
    price: Money
    regular: Money | None
    link: str
    ends_at: int | None
    checked_at: int
    current: bool   # recently confirmed, and its sale isn't past its end date
    allowed: bool
    activates: str  # steam, own, probably_steam, not_steam, unknown

    @property
    def discount(self) -> int:
        """Whole percent. Never says 100 unless it costs nothing."""
        if not self.regular or self.regular.minor <= self.price.minor:
            return 0
        full, now = self.regular.minor, self.price.minor
        return 100 if now == 0 else min(99, (200 * (full - now) + full) // (2 * full))


@dataclass(frozen=True)
class Low:
    price: Money
    at: int
    all_time: bool  # False: only the lowest since this app started watching


@dataclass(frozen=True)
class Watch:
    game: sqlite3.Row
    offers: list[Offer]
    best: Offer | None
    low: Low | None
    status: str
    checked_at: int | None
    since: int | None
    target: Money | None
    own_target: bool
    min_discount: int
    own_min_discount: bool
    stores: frozenset[str]
    priority: int
    muted: bool
    snoozed: bool
    watching: bool
    by_hand: bool
    owned: bool

    @property
    def on_target(self) -> bool:
        return bool(self.best and self.target and self.best.price <= self.target)

    @property
    def above_low(self) -> Money | None:
        return self.best.price - self.low.price if self.best and self.low else None


def usual_stores(conn: sqlite3.Connection, user_id: int) -> frozenset[str]:
    return _stores(settings.get(conn, user_id, "stores")) or frozenset(ALL_STORES)


def _stores(text: str | None) -> frozenset[str]:
    return frozenset((text or "").split("|")) & frozenset(ALL_STORES)


def lowest(conn: sqlite3.Connection, game_id: int, currency: str) -> Low | None:
    """The lowest price on record, and whether anyone vouches for it as the lowest ever."""
    own = conn.execute(
        "SELECT minor, at FROM price_changes WHERE game_id = ? AND state = 'offer' AND currency = ? "
        "ORDER BY minor, at LIMIT 1", (game_id, currency)
    ).fetchone()
    fact = conn.execute(
        "SELECT low_minor, low_at FROM price_facts WHERE game_id = ? AND low_currency = ?",
        (game_id, currency),
    ).fetchone()
    if fact and (not own or fact["low_minor"] <= own["minor"]):
        return Low(Money(fact["low_minor"], currency), fact["low_at"], True)
    return Low(Money(own["minor"], currency), own["at"], bool(fact)) if own else None


def load(conn: sqlite3.Connection, user_id: int, game_id: int, now: int) -> Watch | None:
    game = conn.execute("SELECT * FROM games WHERE id = ?", (game_id,)).fetchone()
    if not game:
        return None
    currency = settings.get(conn, user_id, "currency")
    mine = conn.execute(
        "SELECT * FROM watch_settings WHERE user_id = ? AND game_id = ?", (user_id, game_id)
    ).fetchone()
    stores = _stores(mine["stores"] if mine else "") or usual_stores(conn, user_id)
    key = conn.execute("SELECT steam_key FROM price_facts WHERE game_id = ?", (game_id,)).fetchone()
    offers = [
        Offer(
            r["store"], Money(r["minor"], currency),
            Money(r["regular_minor"], currency) if r["regular_minor"] is not None else None,
            r["link"], r["ends_at"], r["checked_at"],
            r["checked_at"] >= now - GAP and not (r["ends_at"] and r["ends_at"] <= now),
            r["store"] in stores, _activates(r["store"], key["steam_key"] if key else None),
        )
        for r in conn.execute(
            "SELECT * FROM price_state WHERE game_id = ? AND available AND currency = ? "
            "ORDER BY minor, store != 'Steam', store", (game_id, currency)
        )
    ]
    best = next((o for o in offers if o.current and o.allowed), None)
    checked = conn.execute(
        "SELECT max(checked_at) FROM price_checks WHERE game_id = ?", (game_id,)
    ).fetchone()[0]
    since = conn.execute(
        "SELECT min(at) FROM price_changes WHERE game_id = ?", (game_id,)
    ).fetchone()[0]
    entry = conn.execute(
        "SELECT max(state = 'watching') watching, max(state = 'watching' AND source = 'manual') by_hand "
        "FROM watchlist WHERE user_id = ? AND game_id = ?", (user_id, game_id)
    ).fetchone()
    owned = conn.execute(
        "SELECT 1 FROM library WHERE user_id = ? AND game_id = ?", (user_id, game_id)
    ).fetchone()
    target, own_target = None, False
    if mine and mine["target_minor"] is not None and mine["target_currency"] == currency:
        target, own_target = Money(mine["target_minor"], currency), True
    elif regular := _regular(offers):
        off = int(settings.get(conn, user_id, "target_percent"))
        target = Money(regular.minor * (100 - off) // 100, currency)
    own_min = bool(mine and mine["min_discount"] is not None)
    return Watch(
        game, offers, best, lowest(conn, game_id, currency), _status(game, offers, best, checked), checked,
        since, target, own_target,
        mine["min_discount"] if own_min else int(settings.get(conn, user_id, "min_discount")), own_min,
        stores, mine["priority"] if mine else 2, bool(mine and mine["muted"]),
        bool(mine and mine["snoozed_minor"] is not None), bool(entry["watching"]), bool(entry["by_hand"]),
        bool(owned),
    )


def _regular(offers: list[Offer]) -> Money | None:
    """Steam's regular price if known: it is the publisher's own."""
    known = sorted((o for o in offers if o.regular and o.regular.minor), key=lambda o: o.store != "Steam")
    return known[0].regular if known else None


def _activates(store: str, steam_key: int | None) -> str:
    if store == "Steam":
        return "steam"
    if store in OWN_PLATFORM:
        return "own"
    return {1: "probably_steam", 0: "not_steam"}.get(steam_key, "unknown")


def _status(game, offers, best, checked) -> str:
    if best and best.price.minor == 0 and best.regular and best.regular.minor:
        return "free_to_keep"
    if game["is_free"]:
        return "free"
    if best:
        return "offer"
    if any(o.current for o in offers):
        return "other_stores"
    if offers:
        return "stale"
    if not checked:
        return "waiting"
    return {"coming_soon": "coming_soon", "delisted": "delisted"}.get(game["release_state"], "not_sold")


SORTS = ("sale", "price", "low", "target", "priority", "name", "newest")


def overview(conn: sqlite3.Connection, user_id: int, now: int, sort: str = "sale") -> list[Watch]:
    rows = conn.execute(
        "SELECT game_id, max(added_at) added FROM watchlist WHERE user_id = ? AND state = 'watching' "
        "GROUP BY game_id", (user_id,)
    ).fetchall()
    added = {r["game_id"]: r["added"] for r in rows}
    items = [load(conn, user_id, g, now) for g in added]
    big = 10**12

    def key(w: Watch):
        price = w.best.price.minor if w.best else big
        name = w.game["title"].lower()
        return {
            "sale": (not w.best, -(w.best.discount if w.best else 0), name),
            "price": (price, name),
            # A share of the low, not an amount: $2 above a $5 low is further off than above $40.
            "low": (price * 1000 // max(1, w.low.price.minor) if w.best and w.low else big, name),
            "target": (price * 1000 // max(1, w.target.minor) if w.best and w.target else big, name),
            "priority": (w.priority, not w.best, -(w.best.discount if w.best else 0), name),
            "name": (name,),
            "newest": (-added[w.game["id"]], name),
        }[sort]

    return sorted(items, key=key)


def add(conn: sqlite3.Connection, user_id: int, info: StoreGame, now: int) -> tuple[int, bool]:
    """Returns the game and whether it is now watched. Owned games are not."""
    game_id = games.ensure_game(conn, info.app_id, info.title, now)
    games.save_details(conn, game_id, info, now)
    if conn.execute(
        "SELECT 1 FROM library WHERE user_id = ? AND game_id = ?", (user_id, game_id)
    ).fetchone():
        return game_id, False
    conn.execute(
        "INSERT INTO watchlist (user_id, game_id, source, added_at, state_changed_at) "
        "VALUES (?, ?, 'manual', ?, ?) ON CONFLICT(user_id, game_id, source) DO UPDATE SET "
        "state = 'watching', state_changed_at = excluded.state_changed_at", (user_id, game_id, now, now),
    )
    return game_id, True


def remove(conn: sqlite3.Connection, user_id: int, game_id: int, now: int) -> None:
    """Only what was added by hand: a Steam wishlist game would come back with the next sync."""
    conn.execute(
        "UPDATE watchlist SET state = 'removed', state_changed_at = ? WHERE user_id = ? AND game_id = ? "
        "AND source = 'manual'", (now, user_id, game_id),
    )


def change(conn: sqlite3.Connection, user_id: int, game_id: int, **values) -> None:
    """Update some of: target_minor, target_currency, min_discount, stores, priority, muted, snoozed_minor."""
    allowed = {"target_minor", "target_currency", "min_discount", "stores", "priority", "muted", "snoozed_minor"}
    if set(values) - allowed:
        raise KeyError(set(values) - allowed)
    conn.execute("INSERT OR IGNORE INTO watch_settings (user_id, game_id) VALUES (?, ?)", (user_id, game_id))
    conn.execute(
        f"UPDATE watch_settings SET {', '.join(f'{k} = ?' for k in values)} WHERE user_id = ? AND game_id = ?",
        (*values.values(), user_id, game_id),
    )


def read_price(text: str, currency: str) -> Money | None:
    """What a person typed: "12.99", "$12", "12,99". Empty means "use the suggestion"."""
    text = text.strip().strip("$€£").strip()
    if not text:
        return None
    if "," in text and "." not in text and len(text.rsplit(",", 1)[1]) <= 2:
        text = text.replace(",", ".")
    amount = Money.parse(text.replace(",", ""), currency)
    if not 0 <= amount.minor <= 10_000_000:
        raise ValueError("out of range")
    return amount


def timeline(conn: sqlite3.Connection, game_id: int, currency: str, stores: frozenset[str]
             ) -> list[tuple[int, int | None]]:
    """The cheapest price among these stores after each change. None: no known price."""
    now_in: dict[str, int] = {}
    points: list[tuple[int, int | None]] = []
    for r in conn.execute(
        "SELECT * FROM price_changes WHERE game_id = ? AND currency = ? ORDER BY at, id", (game_id, currency)
    ):
        if r["store"] not in stores:
            continue
        if r["state"] == "offer":
            now_in[r["store"]] = r["minor"]
        else:
            now_in.pop(r["store"], None)
        lowest_now = min(now_in.values(), default=None)
        if points and points[-1][0] == r["at"]:
            points[-1] = (r["at"], lowest_now)
        elif not points or points[-1][1] != lowest_now:
            points.append((r["at"], lowest_now))
    return points
