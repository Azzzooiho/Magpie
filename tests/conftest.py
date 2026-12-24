from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from magpie import db
from magpie.config import Config
from magpie.sources.http import PoliteClient
from magpie.web.app import create_app

FIXTURES = Path(__file__).parent / "fixtures"
STEAM_ID = "76561190000000001"
KEY = "SECRET-TEST-KEY"
ORIGIN = {"Origin": "http://testserver"}
NOW = 1_800_000_000


def sample(name: str):
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


class FakeInternet:
    """Answers with saved replies. Any address it doesn't know fails the test."""

    def __init__(self):
        self.calls: list[httpx.Request] = []
        self.replies = {
            "GetPlayerSummaries": sample("profile.json"),
            "ResolveVanityURL": {"response": {"steamid": STEAM_ID, "success": 1}},
            "GetOwnedGames": sample("owned.json"),
            "GetWishlist": sample("wishlist.json"),
            "include_all_purchase_options": sample("steam_prices.json"),
            "GetItems": sample("store_items.json"),
            "IStoreQueryService": {"response": {"metadata": {"total_matching_records": 0}, "store_items": []}},
            "GetTagList": sample("tags.json"),
            "storesearch": sample("search.json"),
            "steamAppID": sample("cheapshark_find.json"),
            "cheapshark.com/api/1.0/deals": {"gameInfo": {"steamworks": "1"}},
            "cheapshark.com/api/1.0/games": sample("cheapshark_games.json"),
        }

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.calls.append(request)
        for part, reply in self.replies.items():
            if part in str(request.url):
                if callable(reply):
                    reply = reply(request)
                if isinstance(reply, Exception):
                    raise reply
                return reply if isinstance(reply, httpx.Response) else httpx.Response(200, json=reply)
        raise AssertionError(f"Unexpected call to {request.url}")

    def count(self, part: str) -> int:
        return sum(part in str(c.url) for c in self.calls)


class Clock:
    def __init__(self, now=NOW):
        self.now, self.slept = float(now), []

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.slept.append(seconds)
        self.now += seconds


@pytest.fixture
def internet():
    return FakeInternet()


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def db_path(tmp_path):
    path = tmp_path / "magpie.db"
    conn = db.connect(path)
    db.migrate(conn)
    conn.close()
    return path


@pytest.fixture
def conn(db_path):
    conn = db.connect(db_path)
    yield conn
    conn.close()


@pytest.fixture
def http(db_path, internet, clock):
    client = PoliteClient(lambda: db.connect(db_path), httpx.MockTransport(internet), clock.sleep, clock)
    yield client
    client.close()


@pytest.fixture
def user_id(conn):
    return conn.execute("INSERT INTO users VALUES (1, 'sam', 'x', 0)").lastrowid


@pytest.fixture(autouse=True)
def no_real_waiting(monkeypatch):
    """Spacing and back-off are tested with a fake clock; page tests needn't sit through them."""
    from functools import partial
    monkeypatch.setattr("magpie.web.app.PoliteClient", partial(PoliteClient, sleep=lambda seconds: None))


def make_app(folder, internet, **changes):
    options = {"data_dir": folder, "steam_api_key": KEY, "run_worker": False, **changes}
    return create_app(Config(**options), httpx.MockTransport(internet))


@pytest.fixture
def app(tmp_path, internet):
    return make_app(tmp_path / "data", internet)


@pytest.fixture
def browser(app):
    with TestClient(app, client=("192.168.1.20", 5000), headers=ORIGIN) as client:
        yield client


@pytest.fixture
def signed_in(browser):
    reply = browser.post(
        "/start", data={"name": "sam", "password": "long enough pw", "again": "long enough pw"}
    )
    assert reply.status_code == 200
    return browser
