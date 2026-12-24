"""Choosing games to recommend. The method is in docs/recommendations.md; every number here is explained there."""
from __future__ import annotations

import hashlib
import heapq
import json
import re
import sqlite3
import statistics
from collections import Counter
from dataclasses import dataclass, field

from magpie.core import catalogue, deal_score, deals, games, settings, taste, watch
from magpie.core.matching import edition_of
from magpie.core.money import Money
from magpie.core.prices import save_answer
from magpie.db import transaction
from magpie.sources.base import PriceAnswer, StorePrice

DAY = 86400
FIT, REVIEWS, PRICE = 60, 25, 15             # percent of the ranking
USUAL_PERCENT, USUAL_WEIGHT = 75, 200        # "as if 200 average reviews were added"
SAFE, GEMS, WILD = 7, 2, 1
SAFE_FIT, GEM_FIT, WILD_FIT = 60, 75, (30, 55)
SAFE_REVIEWS, GEM_MOST = 500, 5000
SHORTLIST = 400
ALIKE, ALIKE_COST = 0.7, 25                  # near-duplicates lose up to 25 points
SKIP_BELOW = 55
SHOWN_FOR, REST = 7 * DAY, 30 * DAY          # a pick you never react to makes room for another
UNKNOWN_PRICE = 50
CO_OP = {9, 38, 39, 48}
SINGLE = 2
MOODS = {"short": ("Short",), "friends": (), "relaxing": ("Relaxing", "Cozy", "Wholesome"), "story": ("Story Rich",)}
GENRES = ("Action", "Adventure", "RPG", "Strategy", "Simulation", "Racing", "Sports", "Puzzle", "Platformer",
          "Shooter", "Horror", "Survival", "Base Building", "Roguelike")
HARD = "Difficult"
# Styles people tend to love or avoid. Being new to "Snow" is no warning; being new to "Turn-Based" is.
STYLES = frozenset("""2D|Anime|Automation|Battle Royale|Bullet Hell|Card Battler|Card Game|Choices Matter|City Builder|
Colony Sim|Deckbuilding|Dungeon Crawler|Farming Sim|FMV|Gore|Grand Strategy|Hack and Slash|Hidden Object|Idler|JRPG|Jump Scare|
Management|Massively Multiplayer|Metroidvania|MMORPG|MOBA|Perma Death|Pixel Graphics|Platformer|Point & Click|
Psychological Horror|Puzzle|Puzzle Platformer|PvP|Real Time Tactics|Rhythm|Roguelike|Roguelite|Roguevania|RTS|Side Scroller|
Souls-like|Stealth|Survival Horror|Text-Based|Top-Down|Tower Defense|Traditional Roguelike|Turn-Based|Turn-Based Combat|
Turn-Based Strategy|Turn-Based Tactics|Visual Novel|Walking Simulator|Zombies""".replace("\n", "").split("|"))
REASONS = ("genre", "look", "price", "difficulty")


@dataclass(frozen=True)
class Filters:
    mood: str = ""
    genre: str = ""
    most: int | None = None      # whole units of the account's currency
    players: str = ""            # "single" or "coop"
    controller: bool = False
    linux: bool = False
    since: int | None = None     # release year

    @property
    def any(self) -> bool:
        return self != Filters()


@dataclass
class Pick:
    app_id: int
    title: str
    kind: str                    # safe, gem or wildcard
    score: int
    fit: int
    reviews: int                 # points, after adjusting for how many there are
    price_points: int
    percent: int
    total: int
    because: tuple[str, ...]
    played: bool                 # False: at least one of `because` was picked as a favourite, not played
    shared: list[str]
    but: tuple[str, dict]
    game_id: int = 0
    w: watch.Watch | None = None
    v: deals.Verdict | None = None
    action: str = ""
    advice: tuple[str, dict] = ("", {})
    answer: str = ""


@dataclass
class _Candidate:
    row: sqlite3.Row
    fit: int
    because: tuple[str, ...]
    reviews: float
    score: float
    price: float = UNKNOWN_PRICE
    vector: dict[int, float] = field(default_factory=dict)


def review_points(percent: int, total: int) -> float:
    """50% positive scores 0 and 95% scores 100, after pulling small samples towards average."""
    adjusted = (percent * total + USUAL_PERCENT * USUAL_WEIGHT) / (total + USUAL_WEIGHT)
    return max(0.0, min(100.0, (adjusted - 50) / 45 * 100))


def stem(title: str) -> str:
    """A title without its edition, to spot the same game sold twice."""
    edition = edition_of(title)
    if edition:
        title = title[: title.rfind(edition)]
    return re.sub(r"[\W_]+", "", re.sub(r"[™®©]", "", title).casefold())


def series_of(title: str, named: str = "") -> str:
    """"Portal 2" and "Portal" are one series. The store's own name for it wins."""
    if named:
        return named.casefold()
    short = re.split(r":| - | – ", re.sub(r"[™®©]", "", title))[0].strip()
    return re.sub(r"\s+(\d+|[ivx]+)$", "", short, flags=re.I).casefold() or title.casefold()


# --- fits for the whole catalogue, kept until taste or catalogue changes ------------------------------


def refresh_fits(conn: sqlite3.Connection, user_id: int) -> bool:
    row = conn.execute("SELECT body FROM taste_state WHERE user_id = ?", (user_id,)).fetchone()
    stamp = conn.execute("SELECT count(*), max(fetched_at) FROM catalogue").fetchone()
    marker = f"{hashlib.sha256((row['body'] if row else '').encode()).hexdigest()[:20]} {stamp[0]} {stamp[1]}"
    old = conn.execute("SELECT marker FROM pick_state WHERE user_id = ?", (user_id,)).fetchone()
    if old and old["marker"] == marker:
        return False
    profile = taste.load(conn, user_id)
    rows = []
    for app_id, tags in conn.execute("SELECT app_id, tags FROM catalogue"):
        fit = profile.fit({int(t): w for t, w in json.loads(tags).items()})
        if fit:
            rows.append((user_id, app_id, fit.percent, json.dumps(fit.because)))
    with transaction(conn):
        conn.execute("DELETE FROM pick_fits WHERE user_id = ?", (user_id,))
        conn.executemany("INSERT INTO pick_fits VALUES (?, ?, ?, ?)", rows)
        conn.execute("INSERT OR REPLACE INTO pick_state VALUES (?, ?)", (user_id, marker))
    return True


# --- choosing -----------------------------------------------------------------------------------------


def _catalogue_price(row: sqlite3.Row, currency: str, now: int) -> tuple[Money, Money] | None:
    if row["minor"] is None or row["currency"] != currency:
        return None
    price, regular = Money(row["minor"], currency), Money(row["regular_minor"] or row["minor"], currency)
    return (regular if row["ends_at"] and row["ends_at"] <= now else price), regular


def _price_points(conn, user_id: int, row: sqlite3.Row, currency: str, now: int, checked: dict[int, int]) -> float:
    """The deal score before taste. A game on its regular price scores 0; an unknown price or a free game, 50."""
    if row["is_free"]:
        return UNKNOWN_PRICE
    if row["app_id"] in checked:
        w = watch.load(conn, user_id, checked[row["app_id"]], now)
        if w and w.best:
            return deals.judge(conn, user_id, w, now, before_taste=True).score.value
    known = _catalogue_price(row, currency, now)
    return deal_score.score(*known, fit=100).value if known else UNKNOWN_PRICE


def _candidates(conn, user_id: int, f: Filters, now: int) -> list[_Candidate]:
    names = {r["name"]: r["id"] for r in conn.execute("SELECT id, name FROM tags")}
    currency = settings.get(conn, user_id, "currency")
    where, args = ["f.user_id = :u"], {"u": user_id, "now": now}
    if settings.get(conn, user_id, "show_adult") != "1":
        where.append("NOT c.is_adult")
    # Headset-only games are no use without a headset: only for people who already play in VR.
    if names.get("VR") not in taste.load(conn, user_id).love_tags:
        where.append("NOT c.vr_only")
    if f.controller:
        where.append("c.controller = 2")
    if f.linux:
        where.append("(c.linux OR c.deck_level >= 2)")
    if f.since:
        where.append("c.release_date >= CAST(strftime('%s', :since || '-01-01') AS INTEGER)")
        args["since"] = f"{f.since:04d}"
    if f.most is not None:
        where.append("(c.is_free OR (c.currency = :currency AND "
                     "CASE WHEN c.ends_at <= :now THEN c.regular_minor ELSE c.minor END <= :most))")
        args |= {"currency": currency, "most": f.most * 100}
    blocked = [r[0] for r in conn.execute("SELECT tag_id FROM blocked_tags WHERE user_id = ?", (user_id,))]
    for i, tag in enumerate(blocked):
        where.append(f"instr(c.tags, :b{i}) = 0")
        args[f"b{i}"] = f'"{tag}":'
    skip_apps, skip_stems = _not_again(conn, user_id, now)
    need_tags: list[set[int]] = [{names[n] for n in MOODS[f.mood] if n in names}] if MOODS.get(f.mood) else []
    if f.genre:
        need_tags.append({names[f.genre]} if f.genre in names else set())
    need_co_op = f.players == "coop" or f.mood == "friends"

    # Thousands of rows pass through here: keep only small numbers, and read the winners in full afterwards.
    found: list[tuple[float, int, int, float]] = []
    for r in conn.execute(
        f"SELECT c.app_id, c.title, {'c.tags' if need_tags else 'NULL tags'}, c.player_modes, c.review_percent, "
        "c.review_total, f.fit "
        f"FROM pick_fits f JOIN catalogue c ON c.app_id = f.app_id WHERE {' AND '.join(where)}", args
    ):
        if r["app_id"] in skip_apps or stem(r["title"]) in skip_stems:
            continue
        modes = {int(m) for m in r["player_modes"].split(",") if m}
        if (need_co_op and not modes & CO_OP) or (f.players == "single" and SINGLE not in modes):
            continue
        if need_tags:
            tags = {int(t): w for t, w in json.loads(r["tags"]).items()}
            strong = 0.4 * max(tags.values())  # in the game's top tags in name only is not enough
            if not all(any(tags.get(t, 0) >= strong for t in group) for group in need_tags):
                continue
        reviews = review_points(r["review_percent"], r["review_total"])
        found.append((-(FIT * r["fit"] + REVIEWS * reviews), r["app_id"], r["fit"], reviews))
    # The price can only move a game by 15 points, so far-off games need no price check. Wildcards rank low
    # by design and get their own places.
    found.sort()
    wild = heapq.nsmallest(40, (c for c in found[SHORTLIST:] if WILD_FIT[0] <= c[2] <= WILD_FIT[1]),
                           key=lambda c: (-c[3], c[1]))
    short = found[:SHORTLIST] + wild
    del found
    checked = {int(r[0]): r[1] for r in conn.execute(
        "SELECT e.external_id, e.game_id FROM external_ids e JOIN price_checks p ON p.game_id = e.game_id "
        "WHERE e.source = 'steam' AND p.checked_at > ?", (now - 2 * DAY,))}
    profile = taste.load(conn, user_id)
    chosen = []
    for score, app_id, fit, reviews in short:
        row = conn.execute("SELECT c.*, f.because FROM catalogue c JOIN pick_fits f ON f.app_id = c.app_id "
                           "AND f.user_id = ? WHERE c.app_id = ?", (user_id, app_id)).fetchone()
        c = _Candidate(row, fit, tuple(json.loads(row["because"])), reviews, -score)
        c.vector = taste.vector({int(t): w for t, w in json.loads(row["tags"]).items()}, profile.idf)
        c.price = _price_points(conn, user_id, c.row, currency, now, checked)
        c.score = (c.score + PRICE * c.price) / 100
        chosen.append(c)
    chosen.sort(key=lambda c: (-c.score, c.row["app_id"]))
    return chosen


def _not_again(conn, user_id: int, now: int) -> tuple[set[int], set[str]]:
    """Owned, watched, a favourite, answered, or shown for a week without a reaction."""
    rows = conn.execute(
        """SELECT g.title, e.external_id, g.id, (g.id IN (SELECT game_id FROM library WHERE user_id = :u)
                OR g.id IN (SELECT game_id FROM favourites WHERE user_id = :u)
                OR g.id IN (SELECT game_id FROM watchlist WHERE user_id = :u AND state != 'removed')) mine
           FROM games g JOIN external_ids e ON e.game_id = g.id AND e.source = 'steam'
           WHERE mine
              OR g.id IN (SELECT game_id FROM feedback WHERE user_id = :u AND answer != 'interested')
              OR (g.id IN (SELECT game_id FROM pick_seen WHERE user_id = :u AND last_at - first_at >= :week
                             AND last_at > :now - :rest)
                  AND g.id NOT IN (SELECT game_id FROM feedback WHERE user_id = :u))""",
        {"u": user_id, "week": SHOWN_FOR, "rest": REST, "now": now}).fetchall()
    return {int(r["external_id"]) for r in rows}, {stem(r["title"]) for r in rows if r["mine"]}


def _choose(found: list[_Candidate], filtered: bool) -> list[tuple[str, _Candidate]]:
    chosen: list[tuple[str, _Candidate]] = []
    makers, series, taken = Counter(), set(), set()

    def take(kind: str, pool: list[_Candidate], count: int, key) -> None:
        while count and pool:
            def value(c):
                near = max((taste.alike(c.vector, o.vector) for _, o in chosen), default=0)
                return key(c) - ALIKE_COST * max(0.0, near - ALIKE) / (1 - ALIKE)
            pool = [c for c in pool if c.row["app_id"] not in taken
                    and series_of(c.row["title"], c.row["series"]) not in series
                    and (not c.row["developer"] or makers[c.row["developer"]] < 2)]
            if not pool:
                return
            best = max(pool[:120], key=value)
            chosen.append((kind, best))
            taken.add(best.row["app_id"])
            series.add(series_of(best.row["title"], best.row["series"]))
            makers[best.row["developer"]] += 1
            count -= 1

    by_score = lambda c: c.score  # noqa: E731
    if filtered:  # you asked for something: just the best matches
        take("safe", found, SAFE + GEMS + WILD, by_score)
        return chosen
    take("safe", [c for c in found if c.fit >= SAFE_FIT and c.row["review_total"] >= SAFE_REVIEWS], SAFE, by_score)
    take("gem", [c for c in found if c.fit >= GEM_FIT and c.row["review_total"] < GEM_MOST
                 and c.row["review_percent"] >= 85], GEMS, by_score)
    take("wildcard", sorted((c for c in found if WILD_FIT[0] <= c.fit <= WILD_FIT[1]),
                            key=lambda c: (-c.reviews, c.row["app_id"])), WILD, lambda c: c.reviews)
    return chosen


# --- explaining ---------------------------------------------------------------------------------------


def _shared(c: _Candidate, profile: taste.Taste, names: dict[int, str]) -> list[str]:
    both = sorted(((v * profile.profile.get(t, 0), t) for t, v in c.vector.items()
                   if profile.idf.get(t, 0) >= taste.COMMON and t not in profile.ignore), reverse=True)
    return [names[t] for value, t in both if value > 0 and t in names][:3]


def _downside(c: _Candidate, profile: taste.Taste, names: dict[int, str], now: int) -> tuple[str, dict]:
    """The most useful honest warning the data supports. Never an invented one."""
    r, top = c.row, max(c.vector.values(), default=1)
    modes = {int(m) for m in r["player_modes"].split(",") if m}
    strong = [t for t, v in sorted(c.vector.items(), key=lambda p: -p[1]) if v >= 0.45 * top and t in names]
    disliked = next((t for t in strong if t in profile.avoid), None)
    if disliked:
        return "but.avoid", {"tag": names[disliked]}
    if r["is_early_access"]:
        return "but.early", {}
    if modes and SINGLE not in modes:
        return "but.no_single", {}
    if r["review_percent"] < 80:
        return "but.mixed", {"n": 100 - r["review_percent"]}
    if any(names[t] == HARD for t in strong):
        return "but.hard", {}
    new = next((t for t in strong if names[t] in STYLES and profile.profile.get(t, 0) < 0.01
                and t not in profile.ignore), None)
    if new:
        return "but.new_to_you", {"tag": names[new]}
    if r["release_date"] and r["release_date"] < now - 10 * 365 * DAY:
        return "but.old", {"n": (now - r["release_date"]) // (365 * DAY)}
    if r["review_total"] < 1000:
        return "but.few", {"n": r["review_total"]}
    return "but.none", {"n": 100 - r["review_percent"]}


def usual_sale(conn, game_id: int, currency: str) -> Money | None:
    """The middle price of the Steam sales seen here. Needs three of them; fewer is not "usual"."""
    seen = [r[0] for r in conn.execute(
        "SELECT minor FROM price_changes WHERE game_id = ? AND store = 'Steam' AND state = 'offer' "
        "AND currency = ? AND minor < regular_minor", (game_id, currency))]
    return Money(int(statistics.median_low(seen)), currency) if len(seen) >= 3 else None


def _advise(conn, p: Pick, is_free: bool) -> None:
    w, v = p.w, p.v
    if is_free:
        p.action = "free"
    elif not w or not w.best:
        p.action = "unknown"
    elif p.score < SKIP_BELOW:
        p.action = "skip"
    else:
        p.action = "buy" if v.score.word in ("grab", "good") else "wait"
    if p.action not in ("wait", "skip"):
        return
    usual = usual_sale(conn, p.game_id, w.best.price.currency)
    low = w.low.price if w.low and w.low.all_time else None
    if usual and usual < w.best.price:
        p.advice = "advice.usual", {"price": usual}
    elif low and low.minor == 0:
        p.advice = "advice.was_free", {}
    elif low and low < w.best.price:
        p.advice = "advice.low", {"price": low}
    else:
        p.advice = "advice.unknown", {}


# --- the one call the pages make ----------------------------------------------------------------------


def pick(conn: sqlite3.Connection, user_id: int, now: int, f: Filters = Filters(), limit: int = 10,
         remember: bool = True) -> list[Pick]:
    """`remember=False`: only thinking about them, so they don't count as shown."""
    refresh_fits(conn, user_id)
    profile = taste.load(conn, user_id)
    if not profile.known:
        return []
    names = dict(conn.execute("SELECT id, name FROM tags").fetchall())
    answers = {r["game_id"]: r["answer"] for r in conn.execute(
        "SELECT game_id, answer FROM feedback WHERE user_id = ?", (user_id,))}
    picks = []
    for kind, c in _choose(_candidates(conn, user_id, f, now), f.any)[:limit]:
        r = c.row
        p = Pick(r["app_id"], r["title"], kind, int(c.score + 0.5), c.fit, int(c.reviews + 0.5), int(c.price + 0.5),
                 r["review_percent"], r["review_total"], c.because, not set(c.because) & profile.only_picked,
                 _shared(c, profile, names), _downside(c, profile, names, now))
        with transaction(conn):
            p.game_id = _shown(conn, user_id, r, now, remember)
        p.w = watch.load(conn, user_id, p.game_id, now)
        p.v = deals.judge(conn, user_id, p.w, now, fit=taste.Fit(c.fit, c.because))
        p.answer = answers.get(p.game_id, "")
        _advise(conn, p, bool(r["is_free"]))
        picks.append(p)
    return picks


def _shown(conn, user_id: int, r: sqlite3.Row, now: int, remember: bool) -> int:
    """Give a pick its own game page and remember it was shown, so its price gets a proper check."""
    game_id = games.find_by_app(conn, r["app_id"])
    if game_id is None:
        game_id = games.ensure_game(conn, r["app_id"], r["title"], now)
        games.save_details(conn, game_id, catalogue.as_game(r), r["fetched_at"])
    if r["minor"] is not None and not conn.execute(
        "SELECT 1 FROM price_state WHERE game_id = ?", (game_id,)
    ).fetchone():
        save_answer(conn, game_id, "steam_store", PriceAnswer((StorePrice(
            r["app_id"], "Steam", Money(r["minor"], r["currency"]),
            Money(r["regular_minor"], r["currency"]) if r["regular_minor"] is not None else None,
            f"https://store.steampowered.com/app/{r['app_id']}/", r["ends_at"]),)), r["fetched_at"])
    if not remember:
        return game_id
    conn.execute(
        "INSERT INTO pick_seen VALUES (:u, :g, :now, :now) ON CONFLICT DO UPDATE SET "
        "first_at = CASE WHEN last_at < :now - :rest THEN :now ELSE first_at END, last_at = :now",
        {"u": user_id, "g": game_id, "now": now, "rest": REST})
    return game_id


def needs_prices(picks: list[Pick], now: int) -> bool:
    return any(p.w is None or p.w.checked_at is None or p.w.checked_at < now - DAY for p in picks)


def answer(conn: sqlite3.Connection, user_id: int, game_id: int, said: str, reason: str, now: int) -> None:
    conn.execute(
        "INSERT INTO feedback (user_id, game_id, answer, reason, at) VALUES (?, ?, ?, ?, ?) "
        "ON CONFLICT (user_id, game_id) DO UPDATE SET answer = excluded.answer, reason = excluded.reason, "
        "at = excluded.at", (user_id, game_id, said, reason, now))


def available_filters(conn: sqlite3.Connection) -> set[str]:
    """Only offer a filter when the catalogue can answer it for nearly every game."""
    r = conn.execute(
        "SELECT count(*) n, count(controller) controller, sum(linux IS NOT NULL OR deck_level > 0) linux, "
        "count(release_date) since, sum(player_modes != '') players, sum(is_free OR minor IS NOT NULL) most "
        "FROM catalogue").fetchone()
    return {k for k in ("controller", "linux", "since", "players", "most") if r["n"] and (r[k] or 0) >= 0.9 * r["n"]}


# --- does it work? ------------------------------------------------------------------------------------


def hidden_game_test(conn: sqlite3.Connection, user_id: int, now: int) -> list[dict]:
    """Hide each well-played game in turn and see where the ranking puts it, next to "most reviewed first".
    Price is left out: it says nothing about taste. Nothing is saved."""
    pool = {r["app_id"]: r for r in conn.execute("SELECT app_id, tags, review_percent, review_total FROM catalogue")}
    owned = {int(r[0]): r[1] for r in conn.execute(
        "SELECT e.external_id, l.game_id FROM library l JOIN external_ids e ON e.game_id = l.game_id "
        "WHERE l.user_id = ? AND e.source = 'steam'", (user_id,))}
    tags = {a: {int(t): w for t, w in json.loads(r["tags"]).items()} for a, r in pool.items() if a not in owned}
    quality = {a: (pool[a]["review_percent"], pool[a]["review_total"]) for a in tags}
    results = []
    for g in conn.execute(
        "SELECT g.id, r.percent_positive, r.total FROM library l JOIN games g ON g.id = l.game_id "
        "JOIN reviews r ON r.game_id = g.id WHERE l.user_id = ? AND l.minutes_total >= ? AND g.kind = 'game' "
        "GROUP BY g.id ORDER BY g.id", (user_id, taste.WELL_PLAYED)
    ).fetchall():
        without = taste.Taste(taste.build(conn, user_id, now, without=g["id"]))

        def points(t, percent, total):
            fit = without.fit(t)
            return (FIT * fit.percent + REVIEWS * review_points(percent, total)) if fit else 0
        mine = points(taste.tags_of(conn, g["id"]), g["percent_positive"], g["total"])
        ahead = sum(points(tags[a], *quality[a]) > mine for a in tags)
        popular = sum(total > g["total"] for _, total in quality.values())
        results.append({"place": ahead + 1, "popular_place": popular + 1, "of": len(tags) + 1})
    return results


def forget_unused(conn: sqlite3.Connection, now: int) -> int:
    """Games that were only ever shown as a pick, months ago, with nothing of yours attached."""
    conn.execute("DELETE FROM pick_seen WHERE last_at < ?", (now - 90 * DAY,))
    mine = " AND ".join(f"NOT EXISTS (SELECT 1 FROM {t} x WHERE x.game_id = games.id)" for t in (
        "library", "watchlist", "favourites", "feedback", "pick_seen", "alerts", "watch_settings", "match_issues", "purchases"))
    return conn.execute(f"DELETE FROM games WHERE created_at < ? AND {mine}", (now - 90 * DAY,)).rowcount
