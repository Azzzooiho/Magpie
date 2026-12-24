import json

import pytest

from magpie.core import taste
from tests.conftest import NOW

DAY = 86400
RACING, HORROR, COMMON, PUZZLE, FARM = 1, 2, 3, 4, 5


def game(conn, title, tags, minutes=None, last=NOW - 10 * DAY, kind="game"):
    game_id = conn.execute("INSERT INTO games (title, kind, created_at) VALUES (?, ?, 0)", (title, kind)).lastrowid
    conn.executemany("INSERT INTO game_tags (game_id, tag_id, weight) VALUES (?, ?, ?)",
                     [(game_id, t, w) for t, w in tags.items()])
    if minutes is not None:
        conn.execute("INSERT INTO library (user_id, game_id, source, minutes_total, last_played, added_at) "
                     "VALUES (1, ?, 'steam', ?, ?, 0)", (game_id, minutes, last))
    return game_id


@pytest.fixture
def world(conn, user_id):
    conn.executemany("INSERT OR IGNORE INTO tags (id, name) VALUES (?, ?)",
                     [(1, "Racing"), (2, "Horror"), (3, "Indie"), (4, "Puzzle"), (5, "Farming")])
    kinds = [{RACING: 100, COMMON: 80}, {HORROR: 100, COMMON: 80}, {PUZZLE: 100, COMMON: 80}, {FARM: 100, COMMON: 80}]
    taste.save_sample(conn, {i: kinds[i % 4] | {100 + i % 7: 50} for i in range(200)}, NOW)
    return conn


def fit(conn, tags):
    taste.compute(conn, 1, NOW)
    return taste.load(conn, 1).fit(tags)


def loved_three(conn, tag=RACING):
    return [game(conn, f"Loved {tag} {i}", {tag: 100, COMMON: 50}, 600) for i in range(3)]


def test_finds_what_was_played_and_says_why(world):
    loved_three(world)
    good, bad = fit(world, {RACING: 90, COMMON: 50}), fit(world, {PUZZLE: 90, COMMON: 50})
    assert good.percent > 70 > 40 > bad.percent
    assert good.because[0].startswith("Loved")
    assert taste.load(world, 1).love_tags == [RACING]


def test_one_huge_game_does_not_drown_the_rest():
    big, small = taste.affinity(2000 * 60, NOW, NOW), taste.affinity(20 * 60, NOW, NOW)
    assert big < 3 * small
    assert taste.affinity(63 * 60, None, NOW) == pytest.approx(3 * taste.affinity(180, None, NOW), rel=0.01)
    assert taste.affinity(600, NOW, NOW) == pytest.approx(2 * taste.affinity(600, None, NOW))


def test_too_little_to_go_on_is_unknown_not_a_guess(world):
    assert taste.load(world, 1).fit({RACING: 1}) is None
    game(world, "Only one", {RACING: 100}, 900)
    assert fit(world, {RACING: 100}) is None


def test_favourites_are_enough_to_start(world):
    for i in range(3):
        world.execute("INSERT INTO favourites VALUES (1, ?, 0)", (game(world, f"Fav {i}", {FARM: 100}),))
    assert fit(world, {FARM: 100}).percent > 70


def test_unplayed_and_barely_played_games_are_not_dislikes(world):
    loved_three(world)
    before = fit(world, {PUZZLE: 100, COMMON: 50}).percent
    game(world, "Never started", {PUZZLE: 100}, 0)
    game(world, "Opened once", {PUZZLE: 100}, 5)
    assert fit(world, {PUZZLE: 100, COMMON: 50}).percent >= before
    assert taste.load(world, 1).drop_tags == []


def test_usually_drops_needs_three_games_tried_and_left(world):
    loved_three(world)
    long_ago = NOW - 200 * DAY
    for i in range(2):
        game(world, f"Left {i}", {PUZZLE: 100}, 45, long_ago)
    taste.compute(world, 1, NOW)
    assert taste.load(world, 1).drop_tags == []
    game(world, "Left again", {PUZZLE: 100}, 45, long_ago)
    taste.compute(world, 1, NOW)
    assert taste.load(world, 1).drop_tags == [PUZZLE]


def test_playtests_and_tools_are_ignored(world):
    for i in range(3):
        game(world, f"Tool {i}", {RACING: 100}, 900, kind="software")
    assert fit(world, {RACING: 100}) is None


def test_corrections_win_and_undo_is_exact(world):
    loved_three(world)
    loved_three(world, HORROR)
    game_tags = {HORROR: 100, COMMON: 50}
    before = fit(world, game_tags)
    world.execute("INSERT INTO taste_corrections VALUES (1, ?, -1, 0)", (HORROR,))
    assert fit(world, game_tags).percent < 30 < before.percent
    world.execute("UPDATE taste_corrections SET opinion = 1, tag_id = ?", (PUZZLE,))
    assert fit(world, {PUZZLE: 100}).percent > 50
    assert PUZZLE in taste.load(world, 1).love_tags
    world.execute("DELETE FROM taste_corrections")
    assert fit(world, game_tags) == before


def test_a_broken_sample_never_replaces_a_good_one(world):
    taste.save_sample(world, {1: {1: 1}}, NOW + 1)
    assert world.execute("SELECT count(*) FROM taste_sample").fetchone()[0] == 200
    assert not taste.sample_is_old(world, NOW + 29 * DAY) and taste.sample_is_old(world, NOW + 31 * DAY)


def test_sample_from_steam(http, internet):
    from magpie.sources.steam_store import SteamStore
    item = {"tags": [{"tagid": 7, "weight": 9}], "reviews": {"summary_filtered": {"review_count": 80}}}
    internet.replies["IStoreQueryService"] = {"response": {"metadata": {"total_matching_records": 1000}, "store_items": [
        {"appid": 1, **item}, {"appid": 2, "tags": item["tags"]}, {"appid": 3, **item, "tags": []}]}}
    assert SteamStore(http).sample(pages=2) == {1: {7: 9}}
    starts = [json.loads(c.url.params["input_json"])["query"]["start"] for c in internet.calls]
    assert starts == [0, 500]
