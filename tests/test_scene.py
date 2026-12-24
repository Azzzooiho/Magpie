"""The home screen: what the nest shows must always match what the words say."""
import re
import time

import pytest

from conftest import STEAM_ID
from magpie.core.money import Money
from magpie.core.prices import save_answer
from magpie.sources.base import PriceAnswer, StorePrice
from magpie.web import scene
from test_web import run_jobs


@pytest.fixture
def home(signed_in, app):
    """Loads the home page after putting every watched game at a price, checked some time ago."""
    signed_in.post("/settings/steam", data={"profile": STEAM_ID})
    run_jobs(signed_in)
    app.state.worker.run_due()

    def load(cents=None, hours_ago=0):
        conn, then = app.state.open_db(), int(time.time()) - hours_ago * 3600
        if cents:
            for (game,) in conn.execute("SELECT game_id FROM watchlist").fetchall():
                save_answer(conn, game, "steam_store", PriceAnswer((StorePrice(
                    1, "Steam", Money(cents, "USD"), Money(2000, "USD"), "https://s.test", None),)), then)
        conn.close()
        return signed_in.get("/").text
    return load


def finds(text):
    return len(re.findall('class="find"', text))


def test_good_deals_fill_the_nest(home):
    text = home(300)
    cards = len(re.findall('<li class="deal ', text))
    assert cards and finds(text) == cards and "worth picking up" in text and "shiny find" in text
    assert "asleep" not in text


def test_a_small_sale_leaves_it_calm(home):
    text = home(1900)
    assert "Nothing worth buying today" in text and "Your wallet is safe" in text
    assert finds(text) == 0 and "asleep" in text and "closest to a good price" in text


def test_full_price_is_calm_too(home):
    text = home(2000)
    assert "Nothing worth buying today" in text and '<li class="deal' not in text


def test_nothing_watched(signed_in):
    text = signed_in.get("/").text
    assert "find your games" in text and "Nothing worth buying" not in text


@pytest.mark.parametrize("checked, busy, importing, watching, mood", [
    (1000, False, False, 3, "quiet"), (1000 - 90000, False, False, 3, "unsure"), (None, False, False, 3, "unsure"),
    (None, True, False, 3, "busy"), (None, True, True, 0, "busy"), (None, True, False, 0, "empty")])
def test_calm_is_only_claimed_when_it_is_known(checked, busy, importing, watching, mood):
    picture, good = scene.build([], watching, checked, busy, 1000, importing)
    assert picture.mood == mood and not picture.finds and not good


def test_every_count_has_its_places():
    assert [len(s) for s in scene.SPOTS] == list(range(1, scene.MOST + 1))


def test_colours_can_be_chosen_per_device(signed_in):
    assert "data-look" not in signed_in.get("/").text
    signed_in.post("/settings/look", data={"look": "dark"})
    assert 'data-look="dark"' in signed_in.get("/").text
    signed_in.post("/settings/look", data={"look": "auto"})
    assert "data-look" not in signed_in.get("/").text
