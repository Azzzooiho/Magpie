"""Picks: the ranking, the mix, the reasons, and that every answer can be taken back exactly."""
import json
import re
import time

import httpx
import pytest

from conftest import NOW, STEAM_ID
from magpie.core import catalogue, picks, settings, taste, watch
from magpie.core.money import Money
from magpie.core.picks import Filters
from magpie.core.prices import run_prices
from magpie.sources.base import PriceAnswer, PriceHistoryLow, SourceError, StoreGame, StorePrice
from magpie.sources.http import PoliteClient
from magpie.sources.steam_store import SteamStore
from test_taste import game
from test_web import run_jobs

DAY = 86400
RACING, HORROR, INDIE, PUZZLE, FARM, HARD, COZY = 1, 2, 3, 4, 5, 6, 7


def listed(app_id, title, tags, percent=90, total=6000, price=2000, regular=2000, ends=None, **more):
    more = {"developer": f"Studio {app_id}", "release_date": NOW - 400 * DAY, "player_modes": (2,), "controller": 2,
            "linux": False, "deck_level": 3, **more}
    offer = StorePrice(app_id, "Steam", Money(price, "USD"), Money(regular, "USD"), "https://s.test", ends)
    return StoreGame(app_id, title, "game", release_state="released", tags=tags, review_percent=percent,
                     review_total=total, **more), offer


@pytest.fixture
def world(conn, user_id):
    conn.executemany("INSERT OR IGNORE INTO tags (id, name) VALUES (?, ?)", [
        (1, "Racing"), (2, "Horror"), (3, "Indie"), (4, "Puzzle"), (5, "Farming"), (6, "Difficult"), (7, "Cozy")])
    kinds = [{RACING: 100, INDIE: 80}, {HORROR: 100, INDIE: 80}, {PUZZLE: 100, INDIE: 80}, {FARM: 100, INDIE: 80}]
    taste.save_sample(conn, {i: kinds[i % 4] | {100 + i % 7: 50} for i in range(200)}, NOW)
    for i in range(3):
        game(conn, f"Loved {i}", {RACING: 100, INDIE: 50}, 600)
    taste.compute(conn, 1, NOW)
    return conn


def fill(conn, *games):
    for g, offer in games:
        catalogue.save(conn, g, offer, NOW)


def titles(conn, f=Filters(), now=NOW):
    return [p.title for p in picks.pick(conn, 1, now, f)]


def test_worked_examples():
    assert round(picks.review_points(93, 5000)) == 94
    assert picks.review_points(100, 10) < picks.review_points(95, 10000)
    assert picks.review_points(40, 9000) == 0


def test_same_game_and_same_series_are_recognised():
    assert picks.stem("Example Deluxe Edition") == picks.stem("Example™")
    assert picks.series_of("Portal 2") == picks.series_of("Portal") == "portal"
    assert picks.series_of("Rally IV: Desert") == picks.series_of("Rally")
    assert picks.series_of("Anything", "The Saga") == "the saga"


def test_ranks_by_taste_not_popularity(world):
    fill(world, listed(1, "Good Racer", {RACING: 100, INDIE: 50}, 92, 900),
         listed(2, "Huge Puzzle", {PUZZLE: 100, INDIE: 50}, 92, 900_000))
    found = picks.pick(world, 1, NOW)
    assert found[0].title == "Good Racer" and found[0].because[0].startswith("Loved") and "Racing" in found[0].shared
    expected = (60 * found[0].fit + 25 * picks.review_points(92, 900) + 15 * found[0].price_points) / 100
    assert found[0].score == pytest.approx(expected, abs=1)


def test_never_what_you_have_watch_or_turned_down(world):
    fill(world, *(listed(i, n, {RACING: 100}) for i, n in enumerate(
        ("Owned", "Owned Deluxe Edition", "Watched", "Turned Down", "Played", "Fresh"), 1)))
    now = NOW
    from magpie.core import games
    ids = {n: games.ensure_game(world, i, n, now) for i, n in ((1, "Owned"), (3, "Watched"), (4, "Turned Down"), (5, "Played"))}
    world.execute("INSERT INTO library (user_id, game_id, source, added_at) VALUES (1, ?, 'manual', 0)", (ids["Owned"],))
    world.execute("INSERT INTO watchlist VALUES (1, ?, 'steam', 'watching', 1, 0, 0)", (ids["Watched"],))
    picks.answer(world, 1, ids["Turned Down"], "not_for_me", "look", now)
    picks.answer(world, 1, ids["Played"], "played", "", now)
    assert titles(world) == ["Fresh"]


def test_the_mix(world):
    fill(world, *(listed(i, f"Safe {chr(64 + i)}", {RACING: 100, 200 + i: 90}, 90, 9000) for i in range(1, 12)),
         *(listed(20 + i, f"Gem {chr(64 + i)}", {RACING: 100, 300 + i: 90}, 95, 300) for i in range(1, 4)),
         listed(40, "Odd One", {HORROR: 100, RACING: 20}, 98, 50_000))
    world.execute("INSERT INTO pick_state VALUES (1, 'x')")
    picks.refresh_fits(world, 1)
    world.execute("UPDATE pick_fits SET fit = 45 WHERE app_id = 40")
    world.execute("UPDATE pick_fits SET fit = 90 WHERE app_id != 40")
    kinds = [p.kind for p in picks.pick(world, 1, NOW)]
    assert kinds == ["safe"] * 7 + ["gem"] * 2 + ["wildcard"]


def test_no_ten_versions_of_the_same_game(world):
    fill(world, *(listed(i, f"Turbo {i}", {RACING: 100}) for i in range(1, 6)),
         *(listed(10 + i, f"Name{chr(65 + i)}", {RACING: 100}, developer="One Studio") for i in range(5)))
    found = titles(world)
    assert sum(t.startswith("Turbo") for t in found) == 1 and sum(t.startswith("Name") for t in found) == 2


def test_warnings_are_true_and_buying_advice_makes_sense(world):
    fill(world, listed(1, "Early Bird", {RACING: 100}, is_early_access=True),
         listed(2, "Party Only", {RACING: 100}, player_modes=(1, 9), price=500),
         listed(3, "Free Ride", {RACING: 100}, is_free=True))
    found = {p.title: p for p in picks.pick(world, 1, NOW)}
    assert found["Early Bird"].but[0] == "but.early" and found["Party Only"].but[0] == "but.no_single"
    assert found["Early Bird"].action == "wait" and found["Early Bird"].advice[0] == "advice.unknown"
    assert found["Party Only"].action == "buy" and found["Free Ride"].action == "free"


def test_the_usual_sale_price_needs_three_sales(world):
    fill(world, listed(1, "Steady", {RACING: 100}))
    p = picks.pick(world, 1, NOW)[0]
    for i, minor in enumerate((1000, 900, 1200)):
        assert picks.usual_sale(world, p.game_id, "USD") is None
        world.execute("INSERT INTO price_changes (game_id, store, state, minor, regular_minor, currency, at) "
                      "VALUES (?, 'Steam', 'offer', ?, 2000, 'USD', ?)", (p.game_id, minor, NOW - DAY * (9 - i)))
    p = picks.pick(world, 1, NOW)[0]
    assert p.advice == ("advice.usual", {"price": Money(1000, "USD")})


def test_filters_and_moods(world):
    fill(world, listed(1, "Cheap", {RACING: 100}, price=500), listed(2, "Dear", {RACING: 100}, price=4000, regular=4000),
         listed(3, "Together", {RACING: 100}, player_modes=(1, 9)), listed(4, "Calm", {RACING: 60, COZY: 100}, controller=0),
         listed(5, "Hardly Calm", {RACING: 100, COZY: 5}, linux=False, deck_level=1),
         listed(6, "Was Cheap", {RACING: 100}, price=500, regular=3000, ends=NOW - 5, release_date=NOW - 4000 * DAY))
    assert set(titles(world, Filters(most=10))) == {"Cheap"}  # an ended sale no longer counts as cheap
    assert titles(world, Filters(mood="friends")) == titles(world, Filters(players="coop")) == ["Together"]
    assert titles(world, Filters(mood="relaxing")) == ["Calm"]
    assert "Calm" not in titles(world, Filters(controller=True))
    assert "Hardly Calm" not in titles(world, Filters(linux=True))
    assert "Was Cheap" not in titles(world, Filters(since=2024))
    assert picks.available_filters(world) == {"controller", "linux", "since", "players", "most"}
    world.execute("UPDATE catalogue SET controller = NULL")
    assert "controller" not in picks.available_filters(world)


def test_adult_headset_and_blocked_games_stay_out(world):
    fill(world, listed(1, "Plain", {RACING: 100}), listed(2, "Adults", {RACING: 100}, is_adult=True),
         listed(3, "Headset", {RACING: 100}, vr_only=True), listed(4, "Scary", {RACING: 100, HORROR: 10}))
    assert set(titles(world)) == {"Plain", "Scary"}
    settings.put(world, 1, "show_adult", "1")
    world.execute("INSERT INTO blocked_tags VALUES (1, ?, 0)", (HORROR,))
    assert set(titles(world)) == {"Plain", "Adults"}


def test_answers_change_the_picks_and_undo_is_exact(world):
    fill(world, listed(1, "Horror Race", {RACING: 60, HORROR: 100}), listed(2, "More Horror", {RACING: 60, HORROR: 95}),
         listed(3, "Pure Race", {RACING: 100}))
    fits = lambda: {r[0]: r[1] for r in world.execute("SELECT app_id, fit FROM pick_fits")}  # noqa: E731
    found = {p.title: p for p in picks.pick(world, 1, NOW)}
    match = lambda tags: taste.load(world, 1).raw(tags)[0]  # noqa: E731
    horror, race = match({RACING: 60, HORROR: 95}), match({RACING: 100})
    before, body = fits(), json.dumps(taste.build(world, 1, NOW))
    picks.answer(world, 1, found["Horror Race"].game_id, "not_for_me", "genre", NOW)
    taste.compute(world, 1, NOW)
    picks.pick(world, 1, NOW)
    assert match({RACING: 60, HORROR: 95}) < horror - 0.2 and match({RACING: 100}) == race  # racing is still loved
    assert "Horror Race" not in titles(world)
    world.execute("DELETE FROM feedback")
    taste.compute(world, 1, NOW)
    picks.pick(world, 1, NOW)
    assert fits() == before and json.dumps(taste.build(world, 1, NOW)) == body


def test_too_difficult_lowers_difficult_games(world):
    fill(world, listed(1, "Hard A", {RACING: 100, HARD: 90}), listed(2, "Hard B", {RACING: 100, HARD: 90}))
    # The sample must know the tag for it to mean anything.
    world.execute("UPDATE taste_sample SET tags = '{\"1\":100,\"6\":90}' WHERE app_id < 10")
    taste.compute(world, 1, NOW)
    p = picks.pick(world, 1, NOW)[0]
    before = taste.load(world, 1).raw({RACING: 100, HARD: 90})[0]
    picks.answer(world, 1, p.game_id, "not_for_me", "difficulty", NOW)
    taste.compute(world, 1, NOW)
    assert taste.load(world, 1).raw({RACING: 100, HARD: 90})[0] < before


def test_a_pick_you_ignore_for_a_week_makes_room_then_may_return(world):
    fill(world, listed(1, "Ignored", {RACING: 100}))
    assert titles(world) == ["Ignored"] == titles(world, now=NOW + 6 * DAY)
    assert titles(world, now=NOW + 8 * DAY) == ["Ignored"]
    assert titles(world, now=NOW + 9 * DAY) == []
    assert titles(world, now=NOW + 40 * DAY) == ["Ignored"]


def test_shown_picks_get_real_prices_and_others_do_not(world):
    fill(world, listed(1, "Shown", {RACING: 100}), listed(2, "Unseen", {PUZZLE: 100}, 40))
    p = picks.pick(world, 1, NOW)[0]
    assert p.w.checked_at is None and picks.needs_prices([p], NOW)

    class Shop:
        name = "cheapshark"
        asked: list = []

        def prices(self, apps):
            self.asked += apps
            return {a: PriceAnswer((StorePrice(a, "Fanatical", Money(400, "USD"), Money(2000, "USD"), "https://f.test"),),
                                   PriceHistoryLow(Money(400, "USD"), NOW - 90 * DAY)) for a in apps}
    run_prices(world, [Shop()], NOW)
    assert Shop.asked == [int(r[0]) for r in world.execute(
        "SELECT external_id FROM external_ids e JOIN pick_seen s USING (game_id)")]
    p = next(p for p in picks.pick(world, 1, NOW) if p.title == "Shown")
    assert p.w.best.store == "Fanatical" and p.action == "buy" and p.v.score.word == "grab"
    assert not watch.overview(world, 1, NOW)  # shown is not watched: no alerts


def test_unknown_taste_gives_no_picks(conn, user_id):
    fill(conn, listed(1, "Any", {RACING: 100}))
    assert picks.pick(conn, 1, NOW) == []


def test_unused_games_are_tidied_but_never_yours(world):
    fill(world, listed(1, "Passing", {RACING: 100}))
    picks.pick(world, 1, NOW)
    count = world.execute("SELECT count(*) FROM games").fetchone()[0]
    assert picks.forget_unused(world, NOW + 50 * DAY) == 0
    assert picks.forget_unused(world, NOW + 100 * DAY) == 1
    assert world.execute("SELECT count(*) FROM games").fetchone()[0] == count - 1


def test_hidden_games_are_found_again(world):
    fill(world, *(listed(i, f"Puzzle {chr(64 + i)}", {PUZZLE: 100, INDIE: 60}, 90, 90_000) for i in range(1, 20)))
    game(world, "Loved 3", {RACING: 100, INDIE: 50}, 600)
    world.execute("INSERT INTO reviews SELECT id, 88, 500, 0 FROM games")
    found = picks.hidden_game_test(world, 1, NOW)
    assert len(found) == 4 and all(r["place"] == 1 and r["popular_place"] == 20 for r in found)


# --- the catalogue ---------------------------------------------------------------------------------


class Source:
    def __init__(self, fail_at=None):
        self.calls, self.fail_at = [], fail_at

    def best_reviewed(self, tag, start, count):
        self.calls.append((tag, start))
        if self.fail_at == len(self.calls):
            raise SourceError("steam_store", "offline")
        n = 1000 * (tag or 0) + start
        return [listed(n + 1, f"Game {n}", {RACING: 1}), listed(n + 2, "Few reviews", {RACING: 1}, total=5)], start < count


def test_catalogue_resumes_after_a_failure_and_rests_for_a_week(world):
    with pytest.raises(SourceError):
        catalogue.run_catalogue(world, Source(fail_at=3), NOW)
    kept = catalogue.size(world)
    assert kept == 2  # the finished part stays
    again = Source()
    assert catalogue.run_catalogue(world, again, NOW + 60).outcome == "ok"
    assert (None, 0) not in again.calls and catalogue.size(world) > kept
    assert not world.execute("SELECT 1 FROM catalogue WHERE title = 'Few reviews'").fetchone()
    while catalogue.due(world, NOW + 120):
        catalogue.run_catalogue(world, again, NOW + 120)
    assert catalogue.due(world, NOW + 8 * DAY)


def test_steam_catalogue_reply(db_path, internet, conn):
    from magpie import db
    item = {"appid": 5, "name": "Example", "type": 0, "tags": [{"tagid": 1, "weight": 9}],
            "categories": {"supported_player_categoryids": [2], "controller_categoryids": [28]},
            "platforms": {"windows": True, "vr_support": {"vrhmd_only": True}, "steam_deck_compat_category": 3},
            "reviews": {"summary_filtered": {"review_count": 80, "percent_positive": 91}},
            "basic_info": {"franchises": [{"name": "Saga"}], "developers": [{"name": "Dev"}]},
            "release": {"steam_release_date": NOW}, "best_purchase_option": {
                "packageid": 1, "final_price_in_cents": "149", "original_price_in_cents": "299", "discount_pct": 50}}
    internet.replies["IStoreQueryService"] = {"response": {"metadata": {"total_matching_records": 300}, "store_items": [item]}}
    store = SteamStore(PoliteClient(lambda: db.connect(db_path), httpx.MockTransport(internet), sleep=lambda s: None))
    [(g, offer)], more = store.best_reviewed(1, 0, 250)
    assert (g.series, g.controller, g.vr_only, g.deck_level, more) == ("Saga", 2, True, 3, True)
    assert offer.price == Money(149, "USD")
    internet.replies["IStoreQueryService"] = {"response": {}}
    with pytest.raises(SourceError):
        store.best_reviewed(1, 250, 250)


# --- pages -----------------------------------------------------------------------------------------


@pytest.fixture
def site(signed_in, app):
    signed_in.post("/settings/steam", data={"profile": STEAM_ID})
    run_jobs(signed_in)
    conn, now = app.state.open_db(), int(time.time())
    conn.executemany("INSERT OR IGNORE INTO tags (id, name) VALUES (?, ?)", [(1, "Racing"), (2, "Horror"), (3, "Indie")])
    taste.save_sample(conn, {i: [{RACING: 9, INDIE: 5}, {HORROR: 9, INDIE: 5}, {PUZZLE: 9}][i % 3] for i in range(200)}, now)
    for i in range(3):
        g = game(conn, f"Loved {i}", {RACING: 100})
        conn.execute("INSERT INTO favourites VALUES (1, ?, ?)", (g, now))
    taste.compute(conn, 1, now)
    for i, name in enumerate(("Apex Road", "Bumper", "Corner"), 900_001):
        catalogue.save(conn, *listed(i, name, {RACING: 100, INDIE: 50 + i % 3}), now)
    conn.execute("UPDATE jobs SET next_run = ?", (now + 9999,))
    yield signed_in
    conn.close()


def test_for_you_page_end_to_end(site):
    text = site.get("/for-you").text
    assert "Because you like Loved" in text and "Maybe not:" in text and "Wait for a sale" in text
    game_id = re.search(r'id="g(\d+)"', text).group(1)
    title = re.search(r'/games/\d+">([^<]+)</a>', text).group(1)
    gone = site.post("/for-you/answer", data={"game_id": game_id, "said": "not_for_me", "back": "most=30&evil=1"})
    assert "Want to say why?" in gone.text and f'id="g{game_id}"' not in gone.text and "evil" not in str(gone.url)
    assert "most=30" in str(gone.url)
    priced = site.post("/for-you/answer", data={"game_id": game_id, "said": "not_for_me", "reason": "price"}).text
    assert "watch its price instead" in priced
    assert title in site.get("/for-you/answers").text
    back = site.post("/for-you/answer", data={"game_id": game_id, "said": "undo", "back": "answers"}).text
    assert "answered any picks yet" in back and f'id="g{game_id}"' in site.get("/for-you").text
    assert "Picked for you" in site.get("/").text


def test_interested_stays_and_loved_becomes_a_favourite(site):
    ids = re.findall(r'id="g(\d+)"', site.get("/for-you").text)
    kept = site.post("/for-you/answer", data={"game_id": ids[0], "said": "interested"}).text
    assert f'id="g{ids[0]}"' in kept and "nudges your taste" in kept
    assert "Did you love it?" in site.post("/for-you/answer", data={"game_id": ids[1], "said": "played"}).text
    site.post("/for-you/answer", data={"game_id": ids[1], "said": "loved"})
    assert site.get("/taste").text.count("Undo") >= 4


def test_blocking_a_tag_and_odd_requests(site):
    site.post("/taste/never", data={"name": "racing"})
    assert 'class="pick"' not in site.get("/for-you").text
    assert "Racing" in site.get("/taste").text.split('id="never"')[1]
    assert "no tag with that name" in site.post("/taste/never", data={"name": "nonsense"}).text
    site.post("/taste/never", data={"undo": 1})
    assert 'class="pick"' in site.get("/for-you?mood=zzz&most=-1&since=99999&genre=%3Cb%3E").text
    assert site.post("/for-you/answer", data={"game_id": 1, "said": "zzz"}).status_code == 404
    assert site.post("/for-you/answer", data={"game_id": 99999, "said": "played"}).status_code == 404


def test_a_new_account_is_told_what_to_do(signed_in):
    assert "Pick favourites" in signed_in.get("/for-you").text


def test_upgrade_from_milestone_4_keeps_everything(tmp_path):
    from magpie import db
    old = db.connect(tmp_path / "old.db")
    for _, sql in db.migrations()[:3]:
        old.executescript(sql)
    old.execute("PRAGMA user_version = 3")
    old.execute("INSERT INTO users VALUES (1, 'sam', 'x', 0)")
    old.execute("INSERT INTO games (id, title, created_at) VALUES (7, 'Kept', 0)")
    old.execute("INSERT INTO taste_corrections VALUES (1, 2, -1, 0)")
    old.execute("INSERT INTO favourites VALUES (1, 7, 0)")
    assert db.migrate(old, tmp_path / "backups") == len(db.migrations()) - 3
    assert old.execute("SELECT title FROM games").fetchone()[0] == "Kept"
    assert old.execute("SELECT count(*) FROM taste_corrections JOIN favourites USING (user_id)").fetchone()[0] == 1
    assert picks.pick(old, 1, NOW) == []
