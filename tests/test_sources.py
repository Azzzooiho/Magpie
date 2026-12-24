import httpx
import pytest
from conftest import KEY, NOW, STEAM_ID, sample

from magpie.core.money import Money
from magpie.sources.base import SourceError
from magpie.sources.cheapshark import CheapShark
from magpie.sources.http import PoliteClient, retry_after_seconds
from magpie.sources.steam_store import SteamStore
from magpie.sources.steam_web import SteamWeb, read_profile_text


@pytest.mark.parametrize("text, expected", [
    (f"https://steamcommunity.com/profiles/{STEAM_ID}/", ("id", STEAM_ID)),
    (STEAM_ID, ("id", STEAM_ID)),
    ("steamcommunity.com/id/some-one?x=1", ("name", "some-one")),
    ("  someone ", ("name", "someone")),
])
def test_profile_text(text, expected):
    assert read_profile_text(text) == expected


@pytest.mark.parametrize("text", ["", "a b", "https://steamcommunity.com/profiles/123", "x' OR 1=1"])
def test_bad_profile_text(text):
    with pytest.raises(SourceError) as problem:
        read_profile_text(text)
    assert problem.value.code == "bad_profile"


def test_key_is_sent_in_a_header_and_never_stored(http, internet, conn):
    steam = SteamWeb(http, KEY)
    steam.owned(STEAM_ID)
    steam.wishlist(STEAM_ID)  # without a key Steam pretends the wishlist is empty
    for call in internet.calls:
        assert call.headers["x-webapi-key"] == KEY and KEY not in str(call.url)
    assert KEY not in "\n".join(conn.iterdump())


def test_store_calls_do_not_carry_the_key(http, internet):
    SteamStore(http).details([892970])
    assert "x-webapi-key" not in internet.calls[0].headers


def test_no_key_is_explained(http):
    with pytest.raises(SourceError) as problem:
        SteamWeb(http, "").owned(STEAM_ID)
    assert problem.value.code == "no_key"


def test_empty_replies_mean_unknown_not_nothing(http, internet):
    internet.replies["GetOwnedGames"] = internet.replies["GetWishlist"] = {"response": {}}
    steam = SteamWeb(http, KEY)
    assert steam.owned(STEAM_ID) is None and steam.wishlist(STEAM_ID) is None


def test_store_tells_kinds_apart(http):
    found = SteamStore(http).details([892970, 999999999])
    kinds = {a: g.kind for a, g in found.items()}
    assert kinds == {892970: "game", 413150: "game", 1086940: "game", 2378500: "dlc",
                     1620250: "soundtrack", 9000002: "playtest", 9000001: "game"}
    assert found[2378500].parent_app == 1086940
    assert found[9000001].release_state == "coming_soon" and found[9000001].review_total is None
    assert found[892970].release_state == "released" and found[892970].tags[1662] > 0
    assert not found[1086940].is_adult  # a mainstream game with some nudity isn't "adult content"


def test_cache_saves_calls_and_survives_a_restart(http, internet, clock, db_path):
    SteamStore(http).details([892970])
    from magpie import db
    again = PoliteClient(lambda: db.connect(db_path), httpx.MockTransport(internet), clock.sleep, clock)
    SteamStore(again).details([892970])
    assert internet.count("GetItems") == 1
    clock.now += 4 * 86400
    SteamStore(again).details([892970])
    assert internet.count("GetItems") == 2


def test_calls_are_spaced_out(http, clock):
    steam = SteamWeb(http, KEY)
    steam.owned(STEAM_ID)
    steam.wishlist(STEAM_ID)
    assert sum(clock.slept) >= 1


def test_short_retry_after_is_waited_for(http, internet, clock):
    replies = [httpx.Response(429, headers={"Retry-After": "7"}), httpx.Response(200, json=[])]
    internet.replies["steamAppID"] = lambda _: replies.pop(0)
    assert CheapShark(http).find(1) is None
    assert 7 in clock.slept


def test_long_retry_after_is_respected_even_after_a_restart(http, internet, clock, db_path):
    from magpie import db
    internet.replies["steamAppID"] = httpx.Response(429, headers={"Retry-After": "3600"})
    with pytest.raises(SourceError) as problem:
        CheapShark(http).find(1)
    assert problem.value.code == "rate_limited" and problem.value.retry_at == NOW + 3600
    assert internet.count("steamAppID") == 1
    again = PoliteClient(lambda: db.connect(db_path), httpx.MockTransport(internet), clock.sleep, clock)
    with pytest.raises(SourceError):
        CheapShark(again).find(1)
    assert internet.count("steamAppID") == 1  # no new call while blocked
    clock.now += 3601
    internet.replies["steamAppID"] = []
    assert CheapShark(again).find(1) is None


def test_retry_after_dates():
    assert retry_after_seconds("Thu, 01 Jan 1970 00:01:40 GMT", 40) == 60
    assert retry_after_seconds("soon", 0) is None


@pytest.mark.parametrize("reply, code, calls", [
    (httpx.Response(500), "server", 3),
    (httpx.ConnectError("x"), "offline", 3),
    (httpx.Response(403), "refused", 1),
    (httpx.Response(302, headers={"location": "https://store.steampowered.com/"}), "changed", 1),
    (httpx.Response(200, text="<html>"), "changed", 1),
    (httpx.Response(200, json={"oops": 1}), "changed", 1),
])
def test_failures_have_plain_codes(http, internet, reply, code, calls):
    internet.replies["GetOwnedGames"] = reply
    with pytest.raises(SourceError) as problem:
        SteamWeb(http, KEY).owned(STEAM_ID)
    assert problem.value.code == code and internet.count("GetOwnedGames") == calls


def test_cheapshark_prices_are_exact_and_use_its_links(http, internet):
    answer = CheapShark(http).prices([413150])[413150]
    raw = next(iter(sample("cheapshark_games.json").values()))
    assert answer.low.price == Money.parse(raw["cheapestPriceEver"]["price"], "USD")
    assert answer.offers and all(
        o.link.startswith("https://www.cheapshark.com/redirect?dealID=") for o in answer.offers)
    assert {o.price.currency for o in answer.offers} == {"USD"}
    assert CheapShark(http).gives_steam_key(answer.offers[0]) is True
    assert internet.calls[-1].url.query.decode() == "id=" + raw["deals"][0]["dealID"]


def test_cheapshark_not_knowing_a_game_is_an_answer(http, internet):
    internet.replies["steamAppID"] = httpx.Response(404, json=[])
    assert CheapShark(http).prices([5])[5].offers == ()
    internet.replies["steamAppID"] = httpx.Response(404, text="<html>gone</html>")
    with pytest.raises(SourceError):
        CheapShark(http).prices([6])


def test_cheapshark_ignores_unlisted_stores_and_wrong_games(http, internet):
    raw = sample("cheapshark_games.json")
    key = next(iter(raw))
    raw[key]["deals"] = [{**raw[key]["deals"][0], "storeID": "999", "price": "0.01"}]
    internet.replies["cheapshark.com/api/1.0/games"] = raw
    assert CheapShark(http).prices([413150])[413150].offers == ()
    raw[key]["info"]["steamAppID"] = "12345"
    assert CheapShark(http).prices([413150]) == {}


def test_cheapshark_asks_for_at_most_25_games(http, internet):
    internet.replies["steamAppID"] = lambda r: httpx.Response(200, json=[
        {"gameID": r.url.params["steamAppID"], "steamAppID": r.url.params["steamAppID"]}])
    internet.replies["cheapshark.com/api/1.0/games"] = {}
    CheapShark(http).prices(list(range(1, 61)))
    batches = [c.url.params["ids"] for c in internet.calls if "ids" in c.url.params]
    assert [len(b.split(",")) for b in batches] == [25, 25, 10]


def test_steam_prices_only_count_the_game_itself(http, internet):
    found = SteamStore(http).prices([892970, 1245620, 9000001, 730, 999])
    valheim = found[892970].offers[0]
    assert (valheim.price.minor, valheim.regular.minor, valheim.store) == (2399, 2999, "Steam")
    assert valheim.ends_at and "app/892970" in valheim.link
    assert found[9000001].offers == () and found[9000001].listing.release_state == "coming_soon"
    assert found[730].offers == () and found[730].listing.is_free
    assert found[999].offers == () and found[999].listing is None


@pytest.mark.parametrize("change, price", [
    ({"is_edition": True}, None), ({"included_game_count": 3}, None),
    ({"packageid": None, "bundleid": 5}, None), ({"must_purchase_as_set": True}, None),
    ({"final_price_in_cents": None}, None),
    ({"final_price_in_cents": None, "discount_pct": 100}, 0),
])
def test_a_bundle_or_edition_never_passes_for_the_game(http, internet, change, price):
    raw = sample("steam_prices.json")
    raw["response"]["store_items"] = [i for i in raw["response"]["store_items"] if i["appid"] == 892970]
    raw["response"]["store_items"][0]["best_purchase_option"].update(change)
    internet.replies["include_all_purchase_options"] = raw
    offers = SteamStore(http).prices([892970])[892970].offers
    assert [o.price.minor for o in offers] == ([] if price is None else [price])


def test_a_deal_that_just_ended_is_unknown_not_an_error(http, internet):
    from magpie.sources.base import StorePrice
    from magpie.sources.cheapshark import REDIRECT, CheapShark
    internet.replies["cheapshark.com/api/1.0/deals"] = httpx.Response(404, json=[])
    offer = StorePrice(1, "Fanatical", None, None, f"{REDIRECT}abc")
    assert CheapShark(http).gives_steam_key(offer) is None
