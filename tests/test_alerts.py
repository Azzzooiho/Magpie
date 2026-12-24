import json
from datetime import datetime

import httpx
import pytest

from magpie import db
from magpie.alerts.base import Item, Message, NotSent, shorten
from magpie.alerts.discord import Discord, plain
from magpie.alerts.ntfy import Ntfy
from magpie.core import alerts, watch
from magpie.core.money import Money
from magpie.core.prices import save_answer
from magpie.sources.base import PriceAnswer, PriceHistoryLow, StorePrice

HOUR, DAY = 3600, 86400
NOON = int(datetime(2027, 3, 10, 12).timestamp())


class Post:
    """Stands in for a channel and remembers what it was given."""
    name = "ntfy"

    def __init__(self):
        self.got, self.fail = [], None

    def send(self, message):
        if self.fail:
            raise self.fail
        self.got.append(message)


@pytest.fixture
def post():
    return Post()


@pytest.fixture
def games(conn, user_id):
    def new(n=1, title=None):
        conn.execute("INSERT INTO games (id, title, kind, created_at) VALUES (?, ?, 'game', 0)", (n, title or f"Game {n}"))
        conn.execute("INSERT INTO watchlist (user_id, game_id, source, added_at, state_changed_at) "
                     "VALUES (1, ?, 'manual', 0, 0)", (n,))
        return n
    return new


def usd(cents):
    return Money(cents, "USD")


def offer(conn, game, price, now, regular=2000, low=500, store="Fanatical", ends=None):
    offers = (StorePrice(game, store, usd(price), usd(regular), "https://x.test/go", ends),) if price is not None else ()
    save_answer(conn, game, "cheapshark", PriceAnswer(offers, PriceHistoryLow(usd(low), 1000) if low is not None else None), now)
    conn.execute("INSERT OR REPLACE INTO price_checks (game_id, source, checked_at) VALUES (?, 'cheapshark', ?)", (game, now))


def tell(conn, post, now):
    return alerts.run_alerts(conn, [post] if post else [], now)


def test_target_reached_tells_everything_needed(conn, games, post):
    games(1, "Valheim")
    conn.execute("INSERT INTO settings VALUES (1, 'address', 'http://magpie:8420')")
    watch.change(conn, 1, 1, target_minor=900, target_currency="USD")
    offer(conn, 1, 850, NOON, ends=NOON + 5 * HOUR)
    tell(conn, post, NOON)
    [message] = post.got
    item = message.items[0]
    assert message.title == "Valheim reached your target price"
    assert (item.price, item.was, item.discount, item.store) == ("$8.50", "$20.00", "58% off", "Fanatical")
    assert item.ends == "Ends today at 17:00." and "$5.00" in item.low and "$9.00" in item.reason
    assert item.store_link == "https://x.test/go" and item.page_link == "http://magpie:8420/games/1"


def test_same_deal_is_told_once_even_after_restarts(conn, db_path, games, post):
    games()
    offer(conn, 1, 500, NOON)
    for i in range(5):
        fresh = db.connect(db_path)  # a new process has nothing but the database
        offer(fresh, 1, 500, NOON + i * HOUR // 2)
        tell(fresh, post, NOON + i * HOUR // 2)
        fresh.close()
    assert len(post.got) == 1


def test_tells_again_when_it_drops_further_or_ends_and_returns(conn, games, post):
    games()
    watch.change(conn, 1, 1, target_minor=1000, target_currency="USD")
    prices = [(1000, 1), (990, 1), (900, 2), (900, 2), (2000, 2), (900, 3), (None, 3), (None, 3), (900, 4)]
    for hours, (price, told) in enumerate(prices):
        now = NOON + hours * HOUR // 2
        offer(conn, 1, price, now)
        tell(conn, post, now)
        assert len(post.got) == told, (hours, price)


def test_one_missing_reply_is_not_the_end_of_a_sale(conn, games, post):
    games()
    for hours, price in enumerate([500, None, 500]):
        offer(conn, 1, price, NOON + hours * HOUR)
        tell(conn, post, NOON + hours * HOUR)
    assert len(post.got) == 1


def test_a_smaller_deal_after_a_bigger_one_is_silent(conn, games, post):
    games()
    watch.change(conn, 1, 1, target_minor=1500, target_currency="USD")
    for i, (price, told) in enumerate([(800, 1), (1200, 1), (800, 2)]):
        offer(conn, 1, price, NOON + i * HOUR)
        tell(conn, post, NOON + i * HOUR)
        assert len(post.got) == told


def test_new_and_matched_lows(conn, games, post):
    games(1)
    offer(conn, 1, 500, NOON)          # equals the record of 5.00
    games(2)
    offer(conn, 2, 2000, NOON - DAY)
    offer(conn, 2, 400, NOON, low=400)  # the source has already updated its record
    tell(conn, post, NOON)
    assert sorted(m.title for m in post.got) == ["Game 1 is back at its lowest price", "Game 2 has never been cheaper"]
    assert "$5.00" in next(m for m in post.got if "never" in m.title).items[0].reason


def test_no_record_no_claim(conn, games, post):
    games()
    conn.execute("INSERT INTO settings VALUES (1, 'target_percent', '95')")
    offer(conn, 1, 1000, NOON, low=None)
    tell(conn, post, NOON)
    assert not post.got and not conn.execute("SELECT 1 FROM alerts").fetchone()
    # After a month of watching, our own record counts, and says whose it is.
    for day in range(1, 41):
        offer(conn, 1, 2000 if day < 40 else 900, NOON + day * DAY, low=None)
    tell(conn, post, NOON + 40 * DAY)
    tell(conn, post, NOON + 40 * DAY + 7 * HOUR)  # a smaller deal: in the evening digest
    [a] = conn.execute("SELECT kinds FROM alerts").fetchall()
    assert a["kinds"] == "new_low"
    assert "since" in (post.got[0].items[0].reason)


def test_full_price_never_counts_as_a_low(conn, games, post):
    games()
    offer(conn, 1, 2000, NOON, low=2000)
    tell(conn, post, NOON)
    assert not conn.execute("SELECT 1 FROM alerts").fetchone()


def test_free_to_keep_beats_everything(conn, games, post):
    games()
    watch.change(conn, 1, 1, priority=3)
    offer(conn, 1, 0, NOON, low=0)
    tell(conn, post, NOON)
    assert post.got[0].title == "Game 1 is free to keep" and post.got[0].items[0].price == "Free"


@pytest.mark.parametrize("setting", [{"muted": True}, {"snoozed_minor": 500}, {"min_discount": 90}, {"stores": "Steam"}])
def test_settings_that_keep_it_quiet(conn, games, post, setting):
    games()
    watch.change(conn, 1, 1, **setting)
    offer(conn, 1, 500, NOON)
    tell(conn, post, NOON)
    assert not post.got


def test_owned_games_are_silent(conn, games, post):
    games()
    conn.execute("INSERT INTO library (user_id, game_id, source, added_at) VALUES (1, 1, 'manual', 0)")
    offer(conn, 1, 500, NOON)
    tell(conn, post, NOON)
    assert not post.got


def test_quiet_hours_wait_until_morning_then_tell_the_truth(conn, games, post):
    night = NOON + 11 * HOUR  # 23:00
    games(1), games(2)
    offer(conn, 1, 500, night), offer(conn, 2, 500, night)
    report = tell(conn, post, night)
    assert not post.got and report.again_at == night + 9 * HOUR
    offer(conn, 2, 2000, night + 6 * HOUR)  # over before anyone woke up
    tell(conn, post, night + 9 * HOUR)
    assert [m.items[0].title for m in post.got] == ["Game 1"]
    assert "hours ago" in post.got[0].items[0].checked


def test_dearer_by_morning_but_still_a_deal_is_not_lost(conn, games, post):
    night = NOON + 11 * HOUR
    games()
    watch.change(conn, 1, 1, target_minor=1500, target_currency="USD")
    offer(conn, 1, 800, night)
    tell(conn, post, night)
    offer(conn, 1, 1200, night + 6 * HOUR)
    tell(conn, post, night + 6 * HOUR)
    tell(conn, post, night + 9 * HOUR)
    assert [m.items[0].price for m in post.got] == ["$12.00"]


@pytest.mark.parametrize("hour, quiet", [(21, None), (22, 32), (3, 8), (8, None)])
def test_quiet_until(hour, quiet):
    midnight = NOON - 12 * HOUR
    assert alerts.quiet_until(midnight + hour * HOUR, 22, 8) == (midnight + quiet * HOUR if quiet else None)
    assert alerts.quiet_until(midnight + hour * HOUR, 5, 5) is None


def test_big_sale_becomes_one_message(conn, games, post):
    for n in range(1, 13):
        games(n)
        offer(conn, n, 500, NOON)
    tell(conn, post, NOON)
    assert len(post.got) == 1 and len(post.got[0].items) == 12


def test_daily_limit_then_digest(conn, games, post):
    conn.execute("INSERT INTO settings VALUES (1, 'daily_limit', '2')")
    for n in range(1, 5):
        games(n)
        offer(conn, n, 500, NOON + n * HOUR // 2)
        tell(conn, post, NOON + n * HOUR // 2)
    assert len(post.got) == 2
    evening = NOON + 6 * HOUR
    tell(conn, post, evening + 60)
    assert len(post.got) == 3 and post.got[-1].quiet and len(post.got[-1].items) == 2


def test_small_deals_wait_for_the_digest_unless_they_end_first(conn, games, post):
    games(1), games(2)
    offer(conn, 1, 1000, NOON, low=100)                        # only the suggested target
    offer(conn, 2, 1000, NOON, low=100, ends=NOON + 2 * HOUR)
    tell(conn, post, NOON)
    assert [m.items[0].title for m in post.got] == ["Game 2"]
    offer(conn, 1, 1000, NOON + 5 * HOUR, low=100)
    tell(conn, post, NOON + 6 * HOUR + 60)
    assert post.got[-1].quiet and [i.title for i in post.got[-1].items] == ["Game 1"]
    tell(conn, post, NOON + DAY + 7 * HOUR)
    assert len(post.got) == 2


def test_priority_decides_what_can_wait(conn, games, post):
    games(1), games(2)
    watch.change(conn, 1, 1, priority=1)
    watch.change(conn, 1, 2, priority=3)
    offer(conn, 1, 1000, NOON, low=100), offer(conn, 2, 500, NOON)
    tell(conn, post, NOON)
    assert [m.items[0].title for m in post.got] == ["Game 1"]


def test_crash_while_sending_never_sends_twice(conn, db_path, games, post):
    games()
    offer(conn, 1, 500, NOON)

    class Dies(Post):
        def send(self, message):
            raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        tell(conn, Dies(), NOON)
    conn.close()
    later = db.connect(db_path)
    tell(later, post, NOON + 60)
    assert not post.got
    assert alerts.recent(later, 1)[0]["sent"][0]["state"] == "unsure"
    later.close()


def test_failures_are_retried_or_explained(conn, games, post):
    games()
    offer(conn, 1, 500, NOON)
    post.fail = NotSent("offline", again=True)
    report = tell(conn, post, NOON)
    assert report.outcome == "partial" and report.again_at > NOON
    post.fail = None
    tell(conn, post, NOON + 60)
    assert not post.got  # too soon
    tell(conn, post, report.again_at)
    assert len(post.got) == 1

    games(2)
    offer(conn, 2, 500, NOON + HOUR)
    post.fail = NotSent("unsure", unsure=True)
    tell(conn, post, NOON + HOUR)
    post.fail = None
    tell(conn, post, NOON + 5 * HOUR)
    assert len(post.got) == 1  # it may have arrived, so it is never repeated


def test_without_a_channel_alerts_stay_here_and_never_flood_later(conn, games, post):
    games()
    offer(conn, 1, 500, NOON)
    tell(conn, None, NOON)
    assert alerts.recent(conn, 1)[0]["state"] == "only_here"
    tell(conn, post, NOON + HOUR)
    assert not post.got


ITEM = Item("Half_Life [2](http://bad)", "$5.00", "$10.00", "50% off", "Steam", "Lowest", "Why", "Grab it", "", "now",
            "https://s.test/a", "http://m/games/1", "https://i.test/a.jpg")
WORDS = {"store": "Go to #", "page": "Open", "more": "And # more"}


def sender(kind, reply):
    seen = []

    def answer(request):
        seen.append(request)
        if isinstance(reply, Exception):
            raise reply
        return reply
    link = {"discord": lambda t: Discord("https://discord.com/api/webhooks/1/SECRET", t),
            "ntfy": lambda t: Ntfy("https://ntfy.sh/SECRET", "tk_x", t)}[kind]
    return link(httpx.MockTransport(answer)), seen


def test_discord_message():
    way, seen = sender("discord", httpx.Response(200, json={}))
    way.send(Message("A *title*", "", (ITEM,), False, WORDS))
    body = json.loads(seen[0].content)
    text = body["embeds"][0]["description"]
    assert seen[0].url.params["wait"] == "true" and body["allowed_mentions"] == {"parse": []}
    assert body["embeds"][0]["title"] == r"A \*title\*"
    assert "[Go to Steam](https://s.test/a)" in text and "[Open](http://m/games/1)" in text
    way.send(Message("Many", "", (ITEM,) * 60, True, WORDS))
    text = json.loads(seen[1].content)["embeds"][0]["description"]
    assert len(text) < 4096 and "more" in text and "](http://bad)" not in text


def test_ntfy_message():
    way, seen = sender("ntfy", httpx.Response(200, json={}))
    way.send(Message("Title", "", (ITEM,), False, WORDS))
    body = json.loads(seen[0].content)
    assert str(seen[0].url) == "https://ntfy.sh/" and body["topic"] == "SECRET"
    assert seen[0].headers["authorization"] == "Bearer tk_x"
    assert body["click"] == "http://m/games/1" and [a["url"] for a in body["actions"]] == ["https://s.test/a", "http://m/games/1"]
    way.send(Message("Many", "", (ITEM,) * 60, True, WORDS))
    assert len(json.loads(seen[1].content)["message"].encode()) < 4096


@pytest.mark.parametrize("kind", ["discord", "ntfy"])
@pytest.mark.parametrize("reply, code, again, unsure", [
    (httpx.Response(429, headers={"retry-after": "90"}), "busy", True, False),
    (httpx.Response(404), "refused", False, False),
    (httpx.Response(400), "rejected", False, False),
    (httpx.Response(500), "server", True, False),
    (httpx.ConnectError("https://x/SECRET"), "offline", True, False),
    (httpx.ReadTimeout("https://x/SECRET"), "unsure", False, True),
])
def test_what_went_wrong(kind, reply, code, again, unsure):
    way, _ = sender(kind, reply)
    with pytest.raises(NotSent) as failed:
        way.send(Message("Test"))
    assert (failed.value.code, failed.value.again, failed.value.unsure) == (code, again, unsure)
    assert "SECRET" not in f"{failed.value} {failed.value.detail}"


def test_addresses_are_checked():
    assert Discord("").problem() == Ntfy("").problem() == "missing"
    for bad in ("http://discord.com/api/webhooks/1/a", "https://evil.test/api/webhooks/1/a", "https://discord.com/x"):
        assert Discord(bad).problem() == "wrong"
    assert Ntfy("ntfy.sh/topic").problem() == Ntfy("https://ntfy.sh").problem() == "wrong"
    assert Ntfy("http://pi:8080/deals").problem() == ""


def test_shorten_and_escape():
    assert shorten(["a" * 50] * 9, 200, "# more").endswith("7 more")
    assert plain("@everyone [x](y)") == r"\@everyone \[x\]\(y\)"
