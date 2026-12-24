import json
import re
from pathlib import Path

import httpx
import pytest
from conftest import KEY, ORIGIN, STEAM_ID, make_app
from fastapi.testclient import TestClient

from magpie import db
from magpie.sources.base import SourceError
from magpie.web import auth
from magpie.web.text import _words


def run_jobs(client):
    client.app.state.worker.prepare()
    client.app.state.worker.run_due()


@pytest.fixture
def synced(signed_in, monkeypatch):
    monkeypatch.setattr("magpie.sources.http.PoliteClient._wait_turn", lambda *a: None)
    signed_in.post("/settings/steam", data={"profile": STEAM_ID})
    run_jobs(signed_in)
    return signed_in


def test_everything_needs_a_login(browser):
    browser.follow_redirects = False
    for path in ("/", "/library", "/settings", "/needs-a-look", "/sync", "/covers/1.jpg"):
        assert browser.get(path).headers["location"] == "/login"
    assert browser.post("/sync").status_code == 303
    assert browser.get("/openapi.json").status_code == 404


def test_account_can_only_be_created_once(signed_in):
    signed_in.cookies.clear()
    reply = signed_in.post("/start", data={"name": "eve", "password": "x" * 12, "again": "x" * 12})
    assert reply.url.path == "/login"
    conn = signed_in.app.state.open_db()
    assert [r["name"] for r in conn.execute("SELECT name FROM users")] == ["sam"]


@pytest.mark.parametrize("form", [
    {"name": "sam", "password": "short", "again": "short"},
    {"name": "sam", "password": "long enough pw", "again": "different one"},
    {"name": "  ", "password": "long enough pw", "again": "long enough pw"},
])
def test_account_problems_are_explained(browser, form):
    reply = browser.post("/start", data=form)
    assert reply.status_code == 400 and 'role="alert"' in reply.text


def test_login_logout_and_limit(signed_in):
    old = signed_in.cookies[auth.COOKIE]
    signed_in.post("/logout")
    signed_in.cookies.set(auth.COOKIE, old)
    assert signed_in.get("/").url.path == "/login"  # the old session is dead on the server too
    signed_in.cookies.clear()
    good = {"name": "SAM", "password": "long enough pw"}
    assert signed_in.post("/login", data=good).url.path == "/"
    signed_in.cookies.clear()
    codes = [signed_in.post("/login", data={**good, "password": "wrong"}).status_code for _ in range(6)]
    assert codes == [401] * 5 + [429]
    assert signed_in.post("/login", data=good).status_code == 429


def test_secrets_are_stored_hashed(signed_in):
    dump = "\n".join(signed_in.app.state.open_db().iterdump())
    assert "long enough pw" not in dump and signed_in.cookies[auth.COOKIE] not in dump


def test_cookie_and_headers(browser):
    reply = browser.post("/start", data={"name": "s", "password": "p" * 10, "again": "p" * 10},
                         follow_redirects=False)
    cookie = reply.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=lax" in cookie
    assert "script-src 'self'" in reply.headers["content-security-policy"]
    # "no-referrer" makes real browsers send "Origin: null", which blocks every form.
    assert reply.headers["referrer-policy"] == "same-origin"


@pytest.mark.parametrize("headers", [{"Origin": "https://evil.example"}, {"Origin": "null"},
                                     {"Sec-Fetch-Site": "cross-site"}, {}])
def test_other_sites_cannot_press_buttons(app, headers):
    with TestClient(app, client=("127.0.0.1", 1)) as client:
        assert client.post("/login", data={"name": "a", "password": "b"}, headers=headers).status_code == 403


@pytest.mark.parametrize("address, allowed", [
    ("127.0.0.1", True), ("192.168.0.5", True), ("100.101.1.2", True), ("::1", True),
    ("::ffff:192.168.0.5", True), ("8.8.8.8", False), ("2606:4700::1", False), ("", False)])
def test_only_local_addresses_by_default(tmp_path, internet, address, allowed):
    with TestClient(make_app(tmp_path, internet), client=(address, 1)) as client:
        assert (client.get("/login").status_code == 200) is allowed
    with TestClient(make_app(tmp_path, internet, allow_public=True), client=(address, 1)) as client:
        assert client.get("/login").status_code == 200


def test_steam_setup_sync_and_pages(synced):
    home = synced.get("/").text
    assert "4 games in your library" in home and "2 games on your watchlist" in home
    library = synced.get("/library").text
    watching = synced.get("/watchlist").text
    assert "Valheim" in library and "Not out yet" in watching and "DLC" in watching
    needs = synced.get("/needs-a-look").text
    assert "Vanished Game" in needs
    for page in (home, library, needs, synced.get("/settings").text):
        assert KEY not in page


def test_settling_a_question(synced):
    game = re.search(r'name="game_id" value="(\d+)"', synced.get("/needs-a-look").text).group(1)
    assert "Lovely" in synced.post("/needs-a-look", data={"game_id": game, "kind": "game"}).text


def test_private_profile_is_explained(signed_in, internet):
    from conftest import sample
    internet.replies["GetPlayerSummaries"] = sample("profile_private.json")
    text = signed_in.post("/settings/steam", data={"profile": STEAM_ID}).text
    assert "is private" in text and "Game details" in text


def test_add_and_remove_by_hand(synced):
    found = synced.get("/library", params={"find": "valheim"}).text
    assert "I own this" in found and "Soundtrack" in found
    page = synced.post("/library/add", data={"app_id": 1620250}).text
    assert "Added by you" in page
    game = re.search(r'/library/remove"><input type="hidden" name="game_id" value="(\d+)"', page).group(1)
    assert "Added by you" not in synced.post("/library/remove", data={"game_id": game}).text


def test_search_outage_is_friendly(synced, internet, monkeypatch):
    monkeypatch.setattr("magpie.sources.http.time.sleep", lambda s: None)
    internet.replies["storesearch"] = httpx.Response(403)
    reply = synced.get("/library", params={"find": "x"})
    assert reply.status_code == 200 and "refused the request" in reply.text and "Valheim" in reply.text


def test_sync_button_and_polling(synced):
    busy = synced.post("/sync", headers={"HX-Request": "true"}).text
    assert "Reading your Steam games" in busy and "every 2s" in busy
    run_jobs(synced)
    done = synced.get("/sync?was_busy=1")
    assert "up to date" in done.text and done.headers["hx-refresh"] == "true"


def test_friendly_errors(signed_in, app):
    assert signed_in.get("/nope").status_code == 404 and "Nothing here" in signed_in.get("/nope").text
    assert "Something was missing" in signed_in.post("/library/add", data={"app_id": "abc"}).text

    @app.get("/boom")
    def boom():
        raise RuntimeError(f"secret {KEY}")

    with TestClient(app, client=("127.0.0.1", 1), headers=ORIGIN, raise_server_exceptions=False) as c:
        reply = c.get("/boom")
    assert reply.status_code == 500 and "Your data is safe" in reply.text and KEY not in reply.text


def test_changing_the_password_signs_out_other_devices(signed_in, app):
    with TestClient(app, client=("192.168.1.9", 1), headers=ORIGIN) as phone:
        phone.post("/login", data={"name": "sam", "password": "long enough pw"})
        form = {"current": "long enough pw", "password": "another long one", "again": "another long one"}
        assert signed_in.post("/settings/password", data={**form, "current": "no"}).status_code == 400
        assert signed_in.post("/settings/password", data=form).url.path == "/"
        assert phone.get("/").url.path == "/login"


def test_covers_are_cached_and_checked(synced, internet):
    conn = synced.app.state.open_db()
    game = conn.execute("SELECT id FROM games WHERE title = 'Valheim'").fetchone()[0]
    internet.replies["steamstatic"] = httpx.Response(200, content=b"jpg", headers={"content-type": "image/jpeg"})
    assert synced.get(f"/covers/{game}.jpg").content == b"jpg"
    synced.get(f"/covers/{game}.jpg")
    assert internet.count("steamstatic") == 1
    conn.execute("UPDATE games SET cover = 'steam/apps/../../x.jpg'")
    assert synced.get(f"/covers/{game}.jpg").status_code == 404


def test_no_usage_data_is_collected(app):
    assert not app._native_telemetry.enabled()


def test_every_word_used_exists():
    words, root = _words("en"), Path(auth.__file__).parents[1]
    used = set()
    for file in [*root.rglob("*.py"), *root.rglob("*.html")]:
        used |= set(re.findall(r"""\bt\('([\w.]+\w)'""", file.read_text()))
        used |= set(re.findall(r'"((?:sync|job|tidy|login|account|start|steam|library)\.[a-z_]+)"',
                               file.read_text()))
    for code in re.findall(r'SourceError\([^)]*?"(\w+)"', "".join(
            f.read_text() for f in (root / "sources").glob("*.py"))):
        used.add(f"error.{code}")
    assert {u for u in used if u not in words and not u.endswith((".py", ".html"))} == set()
    assert SourceError and json and db


def test_data_survives_a_restart(synced, tmp_path, internet):
    with TestClient(make_app(tmp_path / "data", internet), client=("127.0.0.1", 1), headers=ORIGIN) as c:
        c.post("/login", data={"name": "sam", "password": "long enough pw"})
        assert "4 games in your library" in c.get("/").text
