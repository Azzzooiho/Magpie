"""The local list of games that picks are chosen from: the best reviewed, overall and per tag.

Chosen by review quality and taste, never by how popular a game is."""
from __future__ import annotations

import json
import sqlite3

from magpie.core import taste
from magpie.core.sync import SyncReport
from magpie.db import transaction
from magpie.sources.base import CatalogueSource, StoreGame, StorePrice

DAY = 86400
FRESH = 7 * DAY
KEEP = 30 * DAY
SIZE = 250
GENERAL_PAGES, TAG_PAGES = 16, 4
MIN_REVIEWS = 50
TASTE_TAGS = 12
PARTS_PER_RUN = 5  # then let other jobs have a turn
MOOD_TAGS = ("Relaxing", "Cozy", "Story Rich", "Short", "Online Co-Op", "Co-op")


def wanted(conn: sqlite3.Connection) -> list[int]:
    """Parts in order of usefulness: the general list, what people here love, then the moods."""
    parts = [0]
    for user in conn.execute("SELECT id FROM users").fetchall():
        t = taste.load(conn, user["id"])
        parts += t.love_tags + list(t.like)
        parts += [tag for tag, _ in sorted(t.profile.items(), key=lambda p: -p[1])
                  if t.idf.get(tag, 0) >= taste.COMMON][:TASTE_TAGS]
    marks = ",".join("?" * len(MOOD_TAGS))
    parts += [r[0] for r in conn.execute(f"SELECT id FROM tags WHERE name IN ({marks}) ORDER BY id", MOOD_TAGS)]
    return list(dict.fromkeys(parts))


def due(conn: sqlite3.Connection, now: int) -> list[int]:
    fresh = {r[0] for r in conn.execute("SELECT tag_id FROM catalogue_parts WHERE fetched_at > ?", (now - FRESH,))}
    return [p for p in wanted(conn) if p not in fresh]


def run_catalogue(conn: sqlite3.Connection, source: CatalogueSource, now: int) -> SyncReport:
    parts = due(conn, now)
    for part in parts[:PARTS_PER_RUN]:
        for page in range(TAG_PAGES if part else GENERAL_PAGES):
            found, more = source.best_reviewed(part or None, page * SIZE, SIZE)
            with transaction(conn):
                for game, offer in found:
                    if game.kind == "game" and game.tags and (game.review_total or 0) >= MIN_REVIEWS:
                        save(conn, game, offer, now)
            if not more:
                break
        conn.execute("INSERT OR REPLACE INTO catalogue_parts VALUES (?, ?)", (part, now))
    conn.execute("DELETE FROM catalogue WHERE fetched_at < ?", (now - KEEP,))
    left = len(parts) > PARTS_PER_RUN
    return SyncReport("ok", "catalogue.more" if left else "catalogue.done", {"n": size(conn)},
                      again_at=now + 1 if left else None)


def size(conn: sqlite3.Connection) -> int:
    return conn.execute("SELECT count(*) FROM catalogue").fetchone()[0]


def save(conn: sqlite3.Connection, g: StoreGame, offer: StorePrice | None, now: int) -> None:
    conn.execute(
        f"INSERT OR REPLACE INTO catalogue VALUES ({','.join('?' * 24)})",
        (g.app_id, g.title, g.developer, g.publisher, g.series, g.description, g.cover, g.release_date, g.is_free,
         g.is_early_access, g.is_adult, g.vr_only, g.controller, g.linux, g.deck_level,
         ",".join(map(str, g.player_modes)), json.dumps(g.tags, separators=(",", ":")), g.review_percent,
         g.review_total, offer.price.minor if offer else None,
         offer.regular.minor if offer and offer.regular else None, offer.price.currency if offer else "",
         offer.ends_at if offer else None, now),
    )


def as_game(r: sqlite3.Row) -> StoreGame:
    return StoreGame(
        app_id=r["app_id"], title=r["title"], kind="game", release_state="released", release_date=r["release_date"],
        is_free=bool(r["is_free"]), is_early_access=bool(r["is_early_access"]), is_adult=bool(r["is_adult"]),
        developer=r["developer"], publisher=r["publisher"], description=r["description"], cover=r["cover"],
        linux=None if r["linux"] is None else bool(r["linux"]), deck_level=r["deck_level"],
        player_modes=tuple(int(m) for m in r["player_modes"].split(",") if m),
        tags={int(t): w for t, w in json.loads(r["tags"]).items()},
        review_percent=r["review_percent"], review_total=r["review_total"])
