"""The budget: exact sums, the best set, and logging a purchase that can be taken back."""
import itertools
import random
import time
from types import SimpleNamespace

import pytest

from conftest import NOW
from magpie import db
from magpie.core import budget, games, settings, taste, watch
from magpie.core.money import Money
from magpie.core.prices import save_answer
from magpie.sources.base import PriceAnswer, PriceHistoryLow, StorePrice
from test_picks import FARM, HORROR, INDIE, PUZZLE, RACING, fill, listed, world  # noqa: F401 - fixture
from test_taste import game

DAY = 86400
usd = lambda minor: Money(minor, "USD")  # noqa: E731


def deal(conn, app_id, title, price, regular, priority=2, tags=None, low=None):
    """A watched game on sale, at its lowest price unless told otherwise."""
    game_id = games.ensure_game(conn, app_id, title, NOW)
    conn.execute("UPDATE games SET kind = 'game', release_state = 'released' WHERE id = ?", (game_id,))
    conn.executemany("INSERT INTO game_tags VALUES (?, ?, ?)", [(game_id, t, w) for t, w in (tags or {RACING: 100}).items()])
    conn.execute("INSERT INTO watchlist VALUES (1, ?, 'manual', 'watching', NULL, 0, 0)", (game_id,))
    watch.change(conn, 1, game_id, priority=priority)
    save_answer(conn, game_id, "cheapshark", PriceAnswer(
        (StorePrice(app_id, "Fanatical", usd(price), usd(regular), "https://f.test"),),
        PriceHistoryLow(usd(low or price), NOW - 200 * DAY)), NOW)
    return game_id


def names(plan):
    return {i.w.game["title"] for i in plan.items}


def test_best_set_matches_trying_everything():
    rng = random.Random(7)
    for _ in range(150):
        options = [(rng.randint(50, 3000), rng.randint(1, 120)) for _ in range(rng.randint(0, 9))]
        room = rng.randint(0, 6000)
        chosen = budget.best_set(options, room, 4)
        value = sum(options[i][1] for i in chosen)
        assert sum(options[i][0] for i in chosen) <= room and len(set(chosen)) == len(chosen) <= 4
        assert value == max(sum(v for _, v in c) for n in range(5) for c in itertools.combinations(options, n)
                            if sum(p for p, _ in c) <= room)


def test_a_full_list_is_quick():
    rng = random.Random(1)
    options = [(rng.randint(99, 6000), 3 * rng.randint(1, 41)) for _ in range(budget.CONSIDERED)]
    start = time.perf_counter()
    budget.best_set(options, 50_000)
    assert time.perf_counter() - start < 2


def test_plan_fits_and_explains_what_it_left_out(world):
    deal(world, 1, "Great", 1000, 4000)
    deal(world, 2, "Greater", 2500, 9900, priority=1)
    deal(world, 3, "Not A Deal", 3900, 4000, low=1000)
    plan = budget.plan(world, 1, usd(3500), NOW)
    assert names(plan) == {"Great", "Greater"} and plan.total == usd(3500) and plan.left_after == usd(0)
    plan = budget.plan(world, 1, usd(3000), NOW)
    assert names(plan) == {"Greater"} and plan.why_missed == "missed"  # high priority wins
    plan = budget.plan(world, 1, usd(1200), NOW)
    assert names(plan) == {"Great"} and (plan.missed.w.game["title"], plan.why_missed) == ("Greater", "too_dear")
    assert not budget.plan(world, 1, usd(0), NOW).items


def test_five_games_are_enough(world):
    for i in range(7):
        deal(world, i + 1, f"Game {i}", 100, 1000)
    plan = budget.plan(world, 1, usd(100_000), NOW)
    assert len(plan.items) == 5 and plan.why_missed == "full"


def test_muted_and_old_prices_stay_out(world):
    muted, old = deal(world, 1, "Muted", 100, 1000), deal(world, 2, "Old", 100, 1000)
    watch.change(world, 1, muted, muted=True)
    world.execute("UPDATE price_state SET checked_at = ? WHERE game_id = ?", (NOW - 9 * DAY, old))
    assert not budget.plan(world, 1, usd(5000), NOW).items


def test_picks_can_join_without_counting_as_shown(world):
    fill(world, listed(50, "A Pick", {RACING: 100}, price=400, regular=2000))
    plan = budget.plan(world, 1, usd(5000), NOW)
    assert names(plan) == {"A Pick"} and plan.items[0].pick
    assert not world.execute("SELECT 1 FROM pick_seen").fetchone()


def test_buying_moves_the_game_and_undo_puts_it_back(world):
    g = deal(world, 1, "Bought", 1000, 4000)
    budget.set_amount(world, 1, usd(3000), NOW)
    first = budget.log(world, 1, g, "Bought", "Fanatical", usd(1000), NOW, NOW)
    assert budget.log(world, 1, g, "Bought", "Fanatical", usd(1000), NOW, NOW + 3) == first  # pressed twice
    w = watch.load(world, 1, g, NOW)
    assert w.owned and not w.watching and budget.state(world, 1, NOW).left == usd(2000)
    budget.undo(world, 1, first, NOW)
    w = watch.load(world, 1, g, NOW)
    assert not w.owned and w.watching and budget.state(world, 1, NOW).left == usd(3000)


def test_undo_never_removes_what_was_already_yours(world):
    g = deal(world, 1, "Mine", 1000, 4000)
    world.execute("INSERT INTO library (user_id, game_id, source, added_at) VALUES (1, ?, 'manual', 0)", (g,))
    budget.undo(world, 1, budget.log(world, 1, g, "Mine", "", usd(5), NOW, NOW), NOW)
    assert watch.load(world, 1, g, NOW).owned
    p = budget.log(world, 1, g, "Mine", "", usd(5), NOW, NOW)
    budget.undo(world, 2, p, NOW)  # someone else's button
    assert world.execute("SELECT 1 FROM purchases").fetchone()


def test_months_keep_their_own_budget_and_nothing_carries_over(world):
    month = lambda text: int(time.mktime(time.strptime(text, "%Y-%m-%d")))  # noqa: E731
    jan, feb, mar = month("2026-01-31"), month("2026-02-01"), month("2026-03-15")
    budget.set_amount(world, 1, usd(2000), jan)
    budget.log(world, 1, None, "In January", "", usd(500), jan, jan)
    budget.log(world, 1, None, "In February", "", usd(2550), feb, feb)
    budget.set_amount(world, 1, usd(4000), mar)
    found = {s.month: s for s, _ in budget.months(world, 1, mar)}
    assert list(found) == ["2026-03", "2026-02", "2026-01"]
    assert found["2026-01"].left == usd(1500) and found["2026-03"].left == usd(4000)
    assert found["2026-02"].left == usd(-550) and found["2026-02"].over == usd(550)
    budget.set_amount(world, 1, None, mar)
    assert budget.state(world, 1, mar).left is None and budget.amount_for(world, 1, "2026-02") == usd(2000)


def test_currencies_are_never_mixed(world):
    budget.set_amount(world, 1, usd(2000), NOW)
    budget.log(world, 1, None, "Abroad", "", Money(900, "EUR"), NOW, NOW)
    s = budget.state(world, 1, NOW)
    assert s.left == usd(2000) and s.other == [Money(900, "EUR")]
    settings.put(world, 1, "currency", "EUR")
    assert budget.state(world, 1, NOW).amount is None  # a dollar budget says nothing about euros


def test_similar_unplayed_games_need_several_and_known_playtime(world):
    this = game(world, "This", {RACING: 100, INDIE: 50})
    world.execute("DELETE FROM library WHERE game_id = ?", (this,))
    unplayed = [game(world, f"Unplayed {i}", {RACING: 100, INDIE: 45}, 0) for i in range(2)]
    game(world, "Different", {HORROR: 100, INDIE: 50}, 0)
    unknown = game(world, "Unknown", {RACING: 100, INDIE: 50}, 0)
    world.execute("UPDATE library SET minutes_total = NULL WHERE game_id = ?", (unknown,))
    assert budget.unplayed_like(world, 1, this) == []
    game(world, "Barely", {RACING: 90, INDIE: 50}, 12)
    assert set(budget.unplayed_like(world, 1, this)) == {"Unplayed 0", "Unplayed 1", "Barely"}
    world.execute("UPDATE library SET missing_since = 1 WHERE game_id = ?", (unplayed[0],))
    assert budget.unplayed_like(world, 1, this) == []


def test_upgrade_from_milestone_5_keeps_everything(tmp_path):
    old = db.connect(tmp_path / "old.db")
    for _, sql in db.migrations()[:4]:
        old.executescript(sql)
    old.execute("PRAGMA user_version = 4")
    old.execute("INSERT INTO users VALUES (1, 'sam', 'x', 0)")
    old.execute("INSERT INTO games (id, title, created_at) VALUES (7, 'Kept', 0)")
    old.execute("INSERT INTO feedback (user_id, game_id, answer, reason, at) VALUES (1, 7, 'played', '', 0)")
    assert db.migrate(old, tmp_path / "backups") == len(db.migrations()) - 4
    assert old.execute("SELECT count(*) FROM feedback JOIN games ON games.id = game_id").fetchone()[0] == 1
    assert budget.state(old, 1, NOW).left is None


# --- pages -----------------------------------------------------------------------------------------


@pytest.fixture
def shop(signed_in, app):
    conn, now = app.state.open_db(), int(time.time())
    g = games.ensure_game(conn, 5, "Bargain", now)
    conn.execute("UPDATE games SET kind = 'game' WHERE id = ?", (g,))
    conn.execute("INSERT INTO watchlist VALUES (1, ?, 'manual', 'watching', NULL, 0, 0)", (g,))
    save_answer(conn, g, "cheapshark", PriceAnswer((StorePrice(5, "Fanatical", usd(999), usd(3999), "https://f.test"),),
                                                   PriceHistoryLow(usd(999), now - 200 * DAY)), now)
    yield SimpleNamespace(web=signed_in, game=g, conn=conn)
    conn.close()


def test_budget_pages_end_to_end(shop):
    web, g = shop.web, shop.game
    assert "Set a monthly budget" in web.get("/").text and "left this month" not in web.get("/").text
    text = web.post("/budget", data={"amount": "$25"}).text
    assert "$25.00 left this month" in text and "Bargain" in text and "costs $9.99 and leaves you $15.01" in text
    assert "$25.00 left this month" in web.get("/").text
    page = web.get(f"/games/{g}").text
    assert "I bought it" in page and 'value="$9.99"' in page
    text = web.post("/budget/bought", data={"game_id": g, "paid": "$9.99", "store": "Fanatical", "on": time.strftime("%Y-%m-%d")}).text
    assert "alerts have stopped" in text and "$15.01 left this month" in text
    assert "I bought it" not in web.get(f"/games/{g}").text
    bought = shop.conn.execute("SELECT id FROM purchases").fetchone()[0]
    assert "$25.00 left this month" in web.post("/budget/undo", data={"purchase": bought}).text
    text = web.post("/budget/bought", data={"title": "<b>DLC</b>", "paid": "30"}).text
    assert "$5.00 past this month" in text and "<b>DLC" not in text and "budget is used up" in text


@pytest.mark.parametrize("data, says", [
    ({"title": "X", "paid": "lots"}, "price"), ({"title": "X", "paid": ""}, "price"), ({"title": " ", "paid": "5"}, "Say what you bought"),
    ({"title": "X", "paid": "5", "on": "2999-01-01"}, "date"), ({"title": "X", "paid": "5", "on": "soon"}, "date")])
def test_mistakes_are_explained_and_nothing_is_saved(shop, data, says):
    reply = shop.web.post("/budget/bought", data=data)
    assert reply.status_code == 400 and says in reply.text
    assert not shop.conn.execute("SELECT 1 FROM purchases").fetchone()


def test_odd_requests(shop, browser):
    assert shop.web.post("/budget/bought", data={"game_id": 999, "paid": "5"}).status_code == 404
    assert shop.web.post("/budget", data={"amount": "-4"}).status_code == 400
    assert shop.web.post("/budget/undo", data={"purchase": 999}).status_code == 200
    assert "left this month" not in shop.web.post("/budget", data={"amount": ""}).text


def test_the_example_in_the_docs():
    assert budget.best_set([(1000, 72), (2500, 108), (800, 42), (1200, 22)], 3000) == (0, 2, 3)
