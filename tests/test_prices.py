import re
import sqlite3

import pytest
from conftest import NOW, STEAM_ID, make_app, sample

from magpie import db
from magpie.core import games, settings, watch
from magpie.core.money import Money
from magpie.core.prices import MISSES, ask_recheck, run_prices
from magpie.jobs.worker import Job, Worker
from magpie.sources.base import Listing, PriceAnswer, PriceHistoryLow, SourceError, StoreGame, StorePrice
from magpie.web import chart

HOUR, DAY = 3600, 86400
usd = lambda cents: Money(cents, "USD")  # noqa: E731


class Shop:
    """A price source whose answers a test sets by hand."""

    def __init__(self, name="steam_store"):
        self.name, self.answers, self.asked, self.error = name, {}, [], None

    def prices(self, app_ids):
        self.asked.append(list(app_ids))
        if self.error:
            raise self.error
        return {a: self.answers.get(a, PriceAnswer()) for a in app_ids}

    def sell(self, app_id, *offers, low=None, listing=None):
        self.answers[app_id] = PriceAnswer(tuple(
            StorePrice(app_id, store, usd(price), usd(regular), f"https://x/{store}", ends)
            for store, price, regular, ends in offers), low, listing)


@pytest.fixture
def shops():
    return Shop(), Shop("cheapshark")


@pytest.fixture
def game(conn, user_id):
    return watch.add(conn, user_id, StoreGame(1, "Nest Builder", "game"), NOW)[0]


@pytest.fixture
def check(conn, shops, game):
    return lambda at=NOW: run_prices(conn, list(shops), at)


def changes(conn):
    return [(r["store"], r["state"], r["minor"]) for r in conn.execute("SELECT * FROM price_changes ORDER BY id")]


def test_saves_only_changes(conn, shops, check, user_id, game):
    shops[0].sell(1, ("Steam", 1000, 2000, None))
    for i in range(5):
        check(NOW + i * 6 * HOUR)
    assert changes(conn) == [("Steam", "offer", 1000)]
    w = watch.load(conn, user_id, game, NOW + DAY)
    assert w.checked_at == NOW + DAY and w.best.discount == 50
    shops[0].sell(1, ("Steam", 2000, 2000, None))
    check(NOW + 2 * DAY)
    assert changes(conn)[1:] == [("Steam", "offer", 2000)]


def test_a_store_must_be_missing_twice(conn, shops, check):
    shops[1].sell(1, ("GOG", 900, 2000, None))
    check()
    shops[1].sell(1)
    check(NOW + 6 * HOUR)
    assert len(changes(conn)) == 1
    shops[1].sell(1, ("GOG", 900, 2000, None))  # it was only a hiccup
    check(NOW + 12 * HOUR)
    assert len(changes(conn)) == 1
    shops[1].sell(1)
    for i in range(MISSES):
        check(NOW + DAY + i * 6 * HOUR)
    assert changes(conn)[-1] == ("GOG", "ended", None)


def test_a_failed_source_changes_nothing_and_is_retried(conn, shops, check, user_id, game):
    shops[0].sell(1, ("Steam", 1000, 2000, None))
    shops[1].sell(1, ("GOG", 900, 2000, None))
    check()
    shops[1].error = SourceError("cheapshark", "server")
    report = check(NOW + 6 * HOUR)
    assert (report.outcome, report.message, report.retry) == ("partial", "prices.partial", True)
    w = watch.load(conn, user_id, game, NOW + 6 * HOUR)
    assert w.best.store == "GOG" and w.best.checked_at == NOW  # still shown, with its real age
    shops[1].error = None
    asked = len(shops[0].asked)
    check(NOW + 6 * HOUR + 900)
    assert len(shops[0].asked) == asked and len(shops[1].asked) == 3  # only the failed one again


def test_everything_failing_is_a_failure(shops, check):
    for shop in shops:
        shop.error = SourceError(shop.name, "offline")
    with pytest.raises(SourceError):
        check()


def test_old_prices_stop_counting(conn, shops, check, user_id, game):
    shops[0].sell(1, ("Steam", 1000, 2000, None))
    check()
    w = watch.load(conn, user_id, game, NOW + 5 * DAY)
    assert w.best is None and w.status == "stale" and w.offers[0].price == usd(1000)


def test_a_hole_in_checking_stays_a_hole(conn, shops, check):
    shops[0].sell(1, ("Steam", 1000, 2000, None))
    check()
    check(NOW + 10 * DAY)
    everything = frozenset(watch.ALL_STORES)
    assert watch.timeline(conn, 1, "USD", everything) == [
        (NOW, 1000), (NOW + 1, None), (NOW + 10 * DAY, 1000)]


def test_a_sale_past_its_end_is_not_a_deal(conn, shops, check, user_id, game):
    shops[0].sell(1, ("Steam", 1000, 2000, NOW + HOUR))
    report = check()
    assert report.again_at == NOW + HOUR + 300
    assert watch.load(conn, user_id, game, NOW + 2 * HOUR).best is None
    shops[0].sell(1, ("Steam", 2000, 2000, None))
    check(NOW + HOUR + 300)  # due again although the interval hasn't passed
    assert watch.load(conn, user_id, game, NOW + 2 * HOUR).best.price == usd(2000)


def test_steam_speaks_for_itself(conn, shops, check, user_id, game):
    shops[0].sell(1, ("Steam", 1500, 2000, None))
    shops[1].sell(1, ("Steam", 1000, 2000, None), ("GOG", 1700, 2000, None))
    check()
    assert watch.load(conn, user_id, game, NOW).best.price == usd(1500)
    shops[0].error = SourceError("steam_store", "changed")  # Steam's unofficial data breaks for good
    check(NOW + 2 * DAY)
    assert watch.load(conn, user_id, game, NOW + 2 * DAY).best.price == usd(1000)


@pytest.mark.parametrize("listing, offers, status", [
    (Listing("released", 5, True), [], "free"),
    (Listing("coming_soon", NOW + DAY, False), [], "coming_soon"),
    (Listing("released", 5, False), [], "not_sold"),
    (Listing("released", 5, False), [("Steam", 0, 2000, NOW + DAY)], "free_to_keep"),
    (Listing("released", 5, False), [("Steam", 0, 0, None)], "offer"),
    (Listing("released", 5, False), [("Steam", 900, 2000, None)], "offer"),
])
def test_statuses(conn, shops, check, user_id, game, listing, offers, status):
    assert watch.load(conn, user_id, game, NOW).status == "waiting"
    shops[0].sell(1, *offers, listing=listing)
    check()
    assert watch.load(conn, user_id, game, NOW).status == status


def test_delisted_games_keep_other_stores(conn, shops, check, user_id, game):
    check()
    conn.execute("UPDATE games SET release_state = 'delisted'")
    assert watch.load(conn, user_id, game, NOW).status == "delisted"
    shops[1].sell(1, ("GOG", 900, 2000, None))
    check(NOW + 6 * HOUR)
    assert watch.load(conn, user_id, game, NOW + 6 * HOUR).best.store == "GOG"


def test_lowest_says_who_vouches_for_it(conn, shops, check, user_id, game):
    shops[0].sell(1, ("Steam", 1000, 2000, None))
    check()
    assert not watch.load(conn, user_id, game, NOW).low.all_time
    shops[1].sell(1, low=PriceHistoryLow(usd(700), 5))
    check(NOW + 6 * HOUR)
    low = watch.load(conn, user_id, game, NOW).low
    assert (low.price, low.at, low.all_time) == (usd(700), 5, True)
    shops[0].sell(1, ("Steam", 600, 2000, None))  # beats the record before CheapShark notices
    check(NOW + 12 * HOUR)
    low = watch.load(conn, user_id, game, NOW).low
    assert (low.price, low.all_time) == (usd(600), True)


def test_only_my_stores_count(conn, shops, check, user_id, game):
    shops[1].sell(1, ("GOG", 900, 2000, None), ("Fanatical", 800, 2000, None))
    check()
    settings.put(conn, user_id, "stores", "GOG|Steam")
    assert watch.load(conn, user_id, game, NOW).best.store == "GOG"
    watch.change(conn, user_id, game, stores="Steam")
    w = watch.load(conn, user_id, game, NOW)
    assert w.best is None and w.status == "other_stores"


def test_targets(conn, shops, check, user_id, game):
    shops[0].sell(1, ("Steam", 1000, 1999, None))
    check()
    w = watch.load(conn, user_id, game, NOW)
    assert (w.target, w.own_target, w.on_target) == (usd(999), False, False)
    watch.change(conn, user_id, game, target_minor=1000, target_currency="USD")
    assert watch.load(conn, user_id, game, NOW).on_target
    watch.change(conn, user_id, game, target_currency="EUR")  # never compared across currencies
    assert not watch.load(conn, user_id, game, NOW).own_target


@pytest.mark.parametrize("typed, cents", [("12.99", 1299), ("$12", 1200), (" 12,99 ", 1299), ("1,200.50", 120050), ("0", 0)])
def test_typed_prices(typed, cents):
    assert watch.read_price(typed, "USD") == usd(cents)


@pytest.mark.parametrize("typed", ["abc", "-5", "1.999", "nan", "99999999"])
def test_typed_nonsense(typed):
    with pytest.raises(ValueError):
        watch.read_price(typed, "USD")


def test_snooze_lasts_for_this_sale(conn, shops, check, user_id, game):
    snoozed = lambda at: watch.load(conn, user_id, game, at).snoozed  # noqa: E731
    shops[0].sell(1, ("Steam", 1000, 2000, None))
    check()
    watch.change(conn, user_id, game, snoozed_minor=1000)
    shops[0].sell(1, ("Steam", 1020, 2000, None))  # a small wobble is still the same sale
    check(NOW + 6 * HOUR)
    assert snoozed(NOW + 6 * HOUR)
    shops[0].sell(1, ("Steam", 2000, 2000, None))
    check(NOW + 12 * HOUR)
    assert not snoozed(NOW + 12 * HOUR)
    watch.change(conn, user_id, game, snoozed_minor=2000)
    shops[0].sell(1, ("Steam", 900, 2000, None))
    check(NOW + 18 * HOUR)
    assert not snoozed(NOW + 18 * HOUR)


def test_owned_or_removed_games_are_left_alone(conn, shops, check, user_id, game):
    watch.remove(conn, user_id, game, NOW)
    assert check().message == "prices.nothing_due" and shops[0].asked == []
    info = StoreGame(1, "Nest Builder", "game")
    games.add_owned_by_hand(conn, user_id, info, NOW)
    assert watch.add(conn, user_id, info, NOW)[1] is False


def test_check_now_skips_what_was_just_checked(conn, shops, check):
    check()
    ask_recheck(conn, NOW + 60)
    assert check(NOW + 60).message == "prices.nothing_due"
    ask_recheck(conn, NOW + 1000)
    assert check(NOW + 1000).message == "prices.done"


def test_a_crash_while_saving_leaves_no_half_check(conn, shops, check, user_id, monkeypatch):
    watch.add(conn, user_id, StoreGame(2, "Second", "game"), NOW)
    shops[0].sell(1, ("Steam", 1000, 2000, None))
    shops[0].answers[2] = PriceAnswer((StorePrice(2, "Steam", usd(5), None, None),))  # breaks a rule
    with pytest.raises(sqlite3.IntegrityError):
        check()
    assert changes(conn) == [] and conn.execute("SELECT count(*) FROM price_checks").fetchone()[0] == 0


def test_a_restart_during_a_check_runs_it_again(conn, shops, check, db_path, clock):
    shops[0].sell(1, ("Steam", 1000, 2000, None))
    jobs = [Job("prices", lambda c: 6 * HOUR, lambda c, now: run_prices(c, list(shops), now))]
    worker = Worker(lambda: db.connect(db_path), jobs, clock)
    worker.prepare()
    conn.execute("UPDATE jobs SET running_since = ?, next_run = ?", (NOW, NOW + 6 * HOUR))
    conn.execute("INSERT INTO job_runs (job, started_at) VALUES ('prices', ?)", (NOW,))
    again = Worker(lambda: db.connect(db_path), jobs, clock)
    again.prepare()
    again.run_due()
    again.run_due()
    assert changes(conn) == [("Steam", "offer", 1000)]
    assert conn.execute("SELECT next_run FROM jobs").fetchone()[0] == NOW + 6 * HOUR


def test_a_partial_check_comes_back_soon(conn, shops, check, db_path, clock):
    shops[1].error = SourceError("cheapshark", "rate_limited", retry_at=NOW + 2000)
    worker = Worker(lambda: db.connect(db_path),
                    [Job("prices", 6 * HOUR, lambda c, now: run_prices(c, list(shops), now))], clock)
    worker.prepare()
    worker.run_due()
    assert conn.execute("SELECT next_run FROM jobs").fetchone()[0] == NOW + 2000


def test_sorting(conn, shops, check, user_id, game):
    watch.add(conn, user_id, StoreGame(2, "Aviary", "game"), NOW + 5)
    watch.add(conn, user_id, StoreGame(3, "Unpriced", "game"), NOW + 6)
    shops[0].sell(1, ("Steam", 1000, 2000, None))
    shops[0].sell(2, ("Steam", 900, 1000, None))
    check()
    names = lambda sort: [w.game["title"][0] for w in watch.overview(conn, user_id, NOW, sort)]  # noqa: E731
    assert names("sale") == ["N", "A", "U"] and names("price") == ["A", "N", "U"]
    assert names("name") == ["A", "N", "U"] and names("newest") == ["U", "A", "N"]
    for sort in watch.SORTS:
        assert len(names(sort)) == 3


def test_chart_shows_the_low_and_the_hole():
    svg = str(chart.draw([(NOW, 1000), (NOW + DAY, None), (NOW + 3 * DAY, 500)], usd(400), "Lowest <ever>",
                         "USD", NOW + 9 * DAY, 760))
    line = re.search(r'class="line" d="([^"]+)"', svg)[1]
    assert line.count("M") == 2 and "Lowest &lt;ever&gt;" in svg and "nan" not in svg
    chart.draw([(NOW, 0)], None, "", "USD", NOW, 360)  # a free game on its first day


# --- pages ----------------------------------------------------------------------------------------


@pytest.fixture
def priced(signed_in, app, internet):
    owned = sample("owned.json")
    owned["response"]["games"] = [g for g in owned["response"]["games"] if g["appid"] == 892970]
    internet.replies["GetOwnedGames"] = owned
    internet.replies["GetWishlist"] = {"response": {"items": [{"appid": 413150}, {"appid": 9000001}]}}
    signed_in.post("/settings/steam", data={"profile": STEAM_ID})
    app.state.worker.prepare()
    app.state.worker.run_due()
    app.state.worker.run_due()
    return signed_in


def page_of(browser, title):
    link = re.search(rf'<a href="(/games/\d+)">{title}', browser.get("/watchlist").text)
    return link[1]


def test_pages_show_prices(priced):
    text = priced.get("/watchlist").text
    assert "$8.99" in text and "40% off" in text and "Lowest ever: $5.99" in text
    assert "Not out yet. Steam says 2027." in text or "Not out yet. Steam says 2028." in text
    game = priced.get(page_of(priced, "Stardew Valley")).text
    assert "above its lowest price ever" in game and "GOG, not Steam" in game
    assert "store.steampowered.com/app/413150" in game
    assert "Stardew Valley" in priced.get("/").text


def test_quick_target_edit(priced):
    game_id = page_of(priced, "Stardew Valley").rsplit("/", 1)[1]
    send = lambda value: priced.post("/watchlist/target", data={"game_id": game_id, "target": value},  # noqa: E731
                                     headers={"HX-Request": "true"}).text
    assert "Target reached" in send("9.50")
    assert "look like a price" in send("cheap") and "9.50" in priced.get("/watchlist").text
    assert "Suggested by" in send("")
    assert priced.post("/watchlist/target", data={"game_id": 999, "target": "1"}).status_code == 404


def test_game_settings_and_snooze(priced):
    url = page_of(priced, "Stardew Valley")
    saved = priced.post(f"{url}/watching", data={"target": "5", "min_discount": "50", "priority": "1",
                                                "muted": "1", "stores": ["GOG"]}).text
    assert "Saved." in saved and "$14.99" in saved
    listed = priced.get("/watchlist").text
    assert "Muted" in listed and "Priority: High" in listed
    assert "End the snooze" in priced.post(f"{url}/snooze", data={"on": "1"}).text
    assert priced.post(f"{url}/watching", data={"target": "x"}).status_code == 400
    assert priced.get("/games/99999").status_code == 404


def test_adding_and_removing_a_game(priced, app):
    assert '"Watch: Valheim"' not in priced.get("/watchlist?find=valheim").text  # owned already
    page = priced.post("/watchlist/add", data={"app_id": "1086940"}).text
    assert "Baldur&#39;s Gate 3" in page and "Stop watching" in page and "Checking prices" in page
    game_id = page_of(priced, "Baldur&#39;s Gate 3").rsplit("/", 1)[1]
    assert "Gate 3" not in priced.post("/watchlist/remove", data={"game_id": game_id}).text


def test_price_settings(priced, app):
    good = {"target_percent": "60", "min_discount": "10", "check_hours": "12", "stores": ["GOG", "Steam"]}
    assert "Saved." in priced.post("/settings/prices", data=good).text
    conn = app.state.open_db()
    assert conn.execute("SELECT interval_seconds FROM jobs WHERE name = 'prices'").fetchone()[0] == 12 * HOUR
    conn.close()
    assert priced.post("/settings/prices", data={**good, "stores": []}).status_code == 400
    assert 'value="60"' in priced.get("/settings").text


def test_new_pages_need_a_login(browser):
    for url in ("/watchlist", "/games/1", "/prices"):
        assert browser.get(url, follow_redirects=False).status_code == 303


def test_upgrade_from_milestone_1_keeps_everything(tmp_path, internet):
    folder = tmp_path / "old"
    folder.mkdir()
    conn = db.connect(folder / "magpie.db")
    number, sql = db.migrations()[0]
    conn.executescript(sql + "; PRAGMA user_version = 1;")
    conn.executescript(
        "INSERT INTO users VALUES (1, 'sam', 'x', 0); INSERT INTO settings VALUES (1, 'steam_id', '5');"
        "INSERT INTO games (id, title, created_at) VALUES (1, 'Kept', 0);"
        "INSERT INTO library (user_id, game_id, source, added_at) VALUES (1, 1, 'manual', 0);")
    conn.close()
    app = make_app(folder, internet)
    conn = app.state.open_db()
    assert conn.execute("SELECT count(*) FROM library").fetchone()[0] == 1
    assert settings.get(conn, 1, "steam_id") == "5" and settings.get(conn, 1, "check_hours") == "6"
    conn.close()
    assert len(list((folder / "backups").glob("*before-v2*"))) == 1
