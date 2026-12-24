"""What you like, worked out from what you played. The method is in docs/recommendations.md."""
from __future__ import annotations

import json
import math
import sqlite3
from bisect import bisect_left, bisect_right
from collections import Counter
from dataclasses import dataclass

DAY = 86400
WELL_PLAYED = 120        # minutes
TRIED = 10               # minutes: less than this says nothing at all
WEAK = 0.25              # how much a barely played game counts
FAVOURITE_HOURS = 30     # a hand-picked favourite counts like a game played this long
MIN_LOVED = 3            # below this, taste is "unknown" rather than guessed
MAX_LOVED = 60
DROP_SUPPORT = 3
COMMON = 1.0             # tags on more than about a third of games describe nothing
SAMPLE_AGE = 30 * DAY
SAMPLE_REVIEWS = 50      # skip games hardly anybody has played
OTHER_KINDS = ("playtest", "software", "demo", "video", "hardware", "soundtrack", "mod")

Vector = dict[int, float]


@dataclass(frozen=True)
class Fit:
    percent: int               # better match than this share of ordinary Steam games
    because: tuple[str, ...]   # the loved games most like it


def _vector(tags: dict[int, int], idf: Vector) -> Vector:
    """A game as a direction in tag space: strong and rare tags stand out."""
    top = max(tags.values(), default=0)
    if not top:
        return {}
    raw = {t: w / top * idf[t] for t, w in tags.items() if idf.get(t, 0) > 0}
    size = math.sqrt(sum(v * v for v in raw.values()))
    return {t: v / size for t, v in raw.items()} if size else {}


def _alike(a: Vector, b: Vector) -> float:
    if len(b) < len(a):
        a, b = b, a
    return sum(v * b[t] for t, v in a.items() if t in b)


class Taste:
    """A finished profile. `known` is False when there is too little to go on."""

    def __init__(self, body: dict):
        ints = lambda d: {int(k): v for k, v in d.items()}  # noqa: E731
        self.known: bool = body.get("known", False)
        self.idf, self.profile = ints(body.get("idf", {})), ints(body.get("profile", {}))
        self.loved = [(g["title"], ints(g["v"]), g.get("id")) for g in body.get("loved", [])]
        self.ignore, self.avoid = set(body.get("ignore", [])), set(body.get("avoid", []))
        self.like = set(body.get("like", []))
        self.cuts: list[float] = body.get("cuts", [])
        self.love_tags: list[int] = body.get("love_tags", [])
        self.drop_tags: list[int] = body.get("drop_tags", [])

    def raw(self, tags: dict[int, int], skip_id: int | None = None) -> tuple[float, tuple[str, ...]] | None:
        vector = _vector(tags, self.idf)
        if not vector or not self.profile:
            return None
        useful = {t: v for t, v in vector.items() if t not in self.ignore}
        closest = sorted(
            ((_alike(useful, v), title) for title, v, game_id in self.loved
             if skip_id is None or game_id != skip_id), reverse=True)[:2]
        near = sum(c for c, _ in closest) / max(1, len(closest))
        # Saying "I love this" about a tag counts as much as having loved a game full of it.
        near = max(near, max((useful[t] for t in self.like if t in useful), default=0) / max(vector.values()))
        value = (_alike(useful, self.profile) + near) / 2
        # An avoided tag costs more the better it describes the game, enough to end up below strangers.
        disliked = max((vector[t] for t in self.avoid if t in vector), default=0) / max(vector.values())
        return value * (1 - disliked) - disliked, tuple(title for c, title in closest if c > 0.15)

    def fit(self, tags: dict[int, int], skip_id: int | None = None) -> Fit | None:
        if not self.known or not self.cuts:
            return None
        found = self.raw(tags, skip_id)
        if found is None:
            return None
        # Games that match equally well share the middle of their range.
        rank = (bisect_left(self.cuts, found[0]) + bisect_right(self.cuts, found[0])) * 50 // len(self.cuts)
        return Fit(max(1, min(99, rank)), found[1])


def tags_of(conn: sqlite3.Connection, game_id: int) -> dict[int, int]:
    return {r[0]: r[1] for r in conn.execute("SELECT tag_id, weight FROM game_tags WHERE game_id = ?", (game_id,))}


_cache: dict[tuple, Taste] = {}


def load(conn: sqlite3.Connection, user_id: int) -> Taste:
    row = conn.execute("SELECT body, computed_at FROM taste_state WHERE user_id = ?", (user_id,)).fetchone()
    if not row:
        return Taste({})
    key = (user_id, row["computed_at"], hash(row["body"]))
    if key not in _cache:
        _cache.clear()
        _cache[key] = Taste(json.loads(row["body"]))
    return _cache[key]


def sample_is_old(conn: sqlite3.Connection, now: int) -> bool:
    newest = conn.execute("SELECT max(fetched_at) FROM taste_sample").fetchone()[0]
    return (newest or 0) < now - SAMPLE_AGE


def save_sample(conn: sqlite3.Connection, games: dict[int, dict[int, int]], now: int) -> None:
    if len(games) < 100:  # never swap a good sample for a broken one
        return
    conn.execute("DELETE FROM taste_sample")
    conn.executemany("INSERT INTO taste_sample VALUES (?, ?, ?)",
                     [(a, json.dumps(t, separators=(",", ":")), now) for a, t in games.items()])


def affinity(minutes: int, last_played: int | None, now: int) -> float:
    """Long play counts, but gently: 63 hours is worth 3 times as much as 3 hours. Recent play counts more."""
    weight = math.log1p(minutes / 60)
    if minutes < WELL_PLAYED:
        weight *= WEAK
    recent = math.exp(-max(0, now - last_played) / (365 * DAY)) if last_played else 0
    return weight * (1 + recent)


def compute(conn: sqlite3.Connection, user_id: int, now: int) -> dict:
    """Rebuild the profile from play history, favourites and corrections. Returns what it saved."""
    sample = [{int(k): v for k, v in json.loads(r[0]).items()} for r in conn.execute("SELECT tags FROM taste_sample")]
    seen = Counter(t for tags in sample for t in tags)
    idf = {t: math.log(len(sample) / (1 + n)) for t, n in seen.items()}
    played = [r for r in conn.execute(
        """SELECT g.id, g.title, g.kind, max(l.minutes_total) minutes, max(l.last_played) last_played,
              EXISTS (SELECT 1 FROM favourites f WHERE f.user_id = :u AND f.game_id = g.id) favourite
            FROM library l JOIN games g ON g.id = l.game_id
            WHERE l.user_id = :u GROUP BY g.id""", {"u": user_id}
    ) if r["kind"] not in OTHER_KINDS]
    evidence = {r["id"]: (r["title"], affinity(r["minutes"] or 0, r["last_played"], now), (r["minutes"] or 0) >= WELL_PLAYED)
                for r in played if (r["minutes"] or 0) >= TRIED}
    for r in conn.execute(
        "SELECT g.id, g.title FROM favourites f JOIN games g ON g.id = f.game_id WHERE f.user_id = ?", (user_id,)
    ):
        before = evidence.get(r["id"], ("", 0, False))[1]
        evidence[r["id"]] = (r["title"], max(before, affinity(FAVOURITE_HOURS * 60, None, now)), True)

    vectors = {g: _vector(tags_of(conn, g), idf) for g in evidence}
    loved = sorted((g for g in evidence if evidence[g][2] and vectors[g]), key=lambda g: -evidence[g][1])
    profile: Counter = Counter()
    for g, (_, weight, _) in evidence.items():
        for t, v in vectors[g].items():
            profile[t] += weight * v
    opinions = {r["tag_id"]: r["opinion"] for r in conn.execute(
        "SELECT tag_id, opinion FROM taste_corrections WHERE user_id = ?", (user_id,))}
    strongest = max(profile.values(), default=1.0)
    for t, opinion in opinions.items():
        if opinion == 1:
            profile[t] = max(profile[t], strongest)
        else:
            profile.pop(t, None)
    size = math.sqrt(sum(v * v for v in profile.values()))

    support = Counter(t for g in loved for t in vectors[g])
    likes = [t for t, _ in profile.most_common() if idf.get(t, 0) >= COMMON and (support[t] >= 2 or opinions.get(t) == 1)]
    # "Usually drop" needs several games tried and left, and none that stuck.
    left = [r["id"] for r in played if TRIED <= (r["minutes"] or 0) < WELL_PLAYED and not r["favourite"]
            and (r["last_played"] or now) < now - 60 * DAY]
    dropped = Counter(t for g in left for t in vectors[g] if idf.get(t, 0) >= COMMON)
    drops = [t for t, n in dropped.most_common() if n >= DROP_SUPPORT and not support[t] and t not in opinions]

    body = {
        "known": len(loved) >= MIN_LOVED and len(sample) >= 100,
        "idf": {t: round(v, 4) for t, v in idf.items()},
        "profile": {t: round(v / size, 5) for t, v in profile.items()} if size else {},
        "loved": [{"id": g, "title": evidence[g][0], "v": {t: round(v, 4) for t, v in vectors[g].items()}}
                  for g in loved[:MAX_LOVED]],
        "like": [t for t, o in opinions.items() if o == 1],
        "ignore": [t for t, o in opinions.items() if o == 0], "avoid": [t for t, o in opinions.items() if o == -1],
        "love_tags": likes[:8], "drop_tags": drops[:5],
    }
    taste = Taste(body)
    raws = sorted(r[0] for tags in sample if (r := taste.raw(tags)))
    body["cuts"] = [round(raws[i * len(raws) // 200], 5) for i in range(200)] if len(raws) >= 100 else []
    conn.execute("INSERT OR REPLACE INTO taste_state VALUES (?, ?, ?)",
                 (user_id, json.dumps(body, separators=(",", ":")), now))
    return body
