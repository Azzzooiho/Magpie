"""The guided setup, keys typed in the browser, and the Health page."""
import os
import stat
import time

import httpx
import pytest
from fastapi.testclient import TestClient

from conftest import KEY, NOW, ORIGIN, STEAM_ID, make_app
from magpie.config import load_config, read_env_file, write_env_file
from magpie.core import health, settings
from test_web import run_jobs

GOOD_KEY = "0123456789ABCDEF0123456789abcdef"
HOOK = "https://discord.com/api/webhooks/123/abc-DEF"
TOPIC = "https://ntfy.sh/a-long-topic"


@pytest.fixture
def fresh(tmp_path, internet):
    """A brand-new server without any key, right after creating the account."""
    app = make_app(tmp_path / "data", internet, steam_api_key="")
    with TestClient(app, client=("192.168.1.20", 5000), headers=ORIGIN) as web:
        web.env = tmp_path / "data" / ".env"
        web.first = web.post("/start", data={"name": "sam", "password": "long enough pw", "again": "long enough pw"})
        yield web


def setting(app, key):
    conn = app.state.open_db()
    try:
        return settings.get(conn, 1, key)
    finally:
        conn.close()


# --- the .env file ---------------------------------------------------------------------------------


def test_env_file_keeps_everything_else_and_stays_private(tmp_path):
    env = tmp_path / ".env"
    env.write_text("# my notes\nSTEAM_API_KEY=old\n\nMAGPIE_PORT=9000\n# STEAM_API_KEY=example\n")
    write_env_file(env, {"STEAM_API_KEY": "new", "NTFY_URL": TOPIC})
    assert env.read_text() == f"# my notes\nSTEAM_API_KEY=new\n\nMAGPIE_PORT=9000\n# STEAM_API_KEY=example\nNTFY_URL={TOPIC}\n"
    assert stat.S_IMODE(env.stat().st_mode) == 0o600 and [f.name for f in tmp_path.iterdir()] == [".env"]


@pytest.mark.parametrize("bad", ["a\nMAGPIE_ALLOW_PUBLIC=1", "a b", 'a"', "a\x00"])
def test_a_value_can_never_add_a_line(tmp_path, bad):
    with pytest.raises(ValueError):
        write_env_file(tmp_path / ".env", {"STEAM_API_KEY": bad})
    assert not list(tmp_path.iterdir())


def test_values_set_by_the_machine_are_known(tmp_path, monkeypatch):
    monkeypatch.setenv("MAGPIE_ENV_FILE", str(tmp_path / ".env"))
    monkeypatch.setenv("NTFY_URL", TOPIC)
    assert load_config().fixed == {"NTFY_URL"} and load_config().keys_file == tmp_path / ".env"


# --- setup, start to finish --------------------------------------------------------------------------


def test_setup_from_start_to_finish(fresh, internet):
    sent = []
    internet.replies["ntfy.sh"] = lambda request: sent.append(request) or httpx.Response(200, json={})
    assert fresh.first.url.path == "/setup/2" and "Steam key" in fresh.first.text
    step = fresh.post("/setup/2", data={"key": f" {GOOD_KEY} "})
    assert step.url.path == "/setup/3" and read_env_file(fresh.env)["STEAM_API_KEY"] == GOOD_KEY
    assert internet.calls[-1].headers["x-webapi-key"] == GOOD_KEY and GOOD_KEY not in str(internet.calls[-1].url)
    step = fresh.post("/setup/3", data={"profile": STEAM_ID})
    assert "Found you" in step.text and "/setup/4" in step.text
    assert fresh.post("/setup/4", data={"stores": ["Steam", "Fanatical"]}).url.path == "/setup/5"
    step = fresh.post("/setup/5", data={"name": "ntfy", "url": TOPIC})
    assert "Has it arrived?" in step.text and len(sent) == 1 and read_env_file(fresh.env)["NTFY_URL"] == TOPIC
    run_jobs(fresh)
    step = fresh.get("/setup/6")
    assert "games in your library" in step.text and "Open Magpie" in step.text
    assert "Setup isn" in fresh.get("/").text
    assert "Setup isn" not in fresh.post("/setup/6").text and setting(fresh.app, "setup") == "done"
    for path in ("/setup/2", "/setup/5", "/settings", "/health"):
        text = fresh.get(path).text
        assert GOOD_KEY not in text and TOPIC not in text


def test_setup_can_be_skipped_and_resumed(fresh):
    fresh.get("/setup/4")
    assert "Continue where you left off" in fresh.get("/").text
    assert fresh.get("/setup").url.path == "/setup/4"
    assert "needs a Steam key first" in fresh.get("/setup/3").text
    assert "no Steam profile yet" in fresh.get("/setup/6").text
    assert fresh.get("/setup/7").status_code == 404 and fresh.post("/setup/9").status_code == 404


def test_keys_survive_a_restart(fresh, internet, monkeypatch):
    fresh.post("/setup/2", data={"key": GOOD_KEY})
    monkeypatch.setenv("MAGPIE_ENV_FILE", str(fresh.env))
    assert load_config().steam_api_key == GOOD_KEY


def test_older_accounts_are_not_sent_through_setup(signed_in, app):
    conn = app.state.open_db()
    conn.execute("DELETE FROM settings WHERE key = 'setup'")
    conn.close()
    assert "Setup isn" not in signed_in.get("/").text


# --- what can go wrong ---------------------------------------------------------------------------------


def test_a_wrong_key_is_never_saved(fresh, internet):
    assert "32 letters" in fresh.post("/setup/2", data={"key": "nope"}).text
    internet.replies["GetPlayerSummaries"] = httpx.Response(403)
    reply = fresh.post("/setup/2", data={"key": GOOD_KEY})
    assert reply.status_code == 400 and "doesn&#39;t accept this key" in reply.text and not fresh.env.exists()
    internet.replies["GetPlayerSummaries"] = httpx.ConnectError("down")
    assert "couldn&#39;t be reached" in fresh.post("/setup/2", data={"key": GOOD_KEY}).text and not fresh.env.exists()


def test_a_working_key_stays_when_a_new_one_fails(signed_in, internet):
    good = internet.replies["GetPlayerSummaries"]
    internet.replies["GetPlayerSummaries"] = lambda r: (
        httpx.Response(200, json=good) if r.headers["x-webapi-key"] == KEY else httpx.Response(403))
    assert signed_in.post("/settings/key", data={"key": GOOD_KEY}).status_code == 400
    assert "accepts this key" in signed_in.post("/settings/key", data={"key": ""}).text


def test_a_private_profile_is_explained(fresh, internet):
    fresh.post("/setup/2", data={"key": GOOD_KEY})
    internet.replies["GetOwnedGames"] = {"response": {}}
    reply = fresh.post("/setup/3", data={"profile": STEAM_ID})
    assert "Game details" in reply.text and "privacy settings" in reply.text and "Skip for now" in reply.text


@pytest.mark.parametrize("name, url", [
    ("ntfy", "ntfy.sh/topic"), ("ntfy", "https://ntfy.sh/a b"), ("ntfy", "https://[bad/topic"), ("ntfy", TOPIC + "\nX=1"),
    ("ntfy", ""), ("discord", "https://evil.test/api/webhooks/1/a"), ("discord", TOPIC)])
def test_odd_alert_addresses_are_refused(fresh, name, url):
    reply = fresh.post("/setup/5", data={"name": name, "url": url})
    assert reply.status_code == 400 and "look like" in reply.text and not fresh.env.exists()


def test_a_failed_test_says_so_and_can_be_tried_again(fresh, internet):
    internet.replies["discord.com"] = httpx.Response(404)
    reply = fresh.post("/setup/5", data={"name": "discord", "url": HOOK})
    assert reply.status_code == 400 and "refused" in reply.text and HOOK not in reply.text
    internet.replies["discord.com"] = httpx.Response(200, json={})
    assert "Has it arrived?" in fresh.post("/setup/5", data={"name": "discord"}).text


def test_a_folder_that_cannot_be_written_is_explained(fresh, monkeypatch):
    def full(*_):
        raise OSError("No space left on device")
    monkeypatch.setattr("magpie.web.app.write_env_file", full)
    reply = fresh.post("/setup/2", data={"key": GOOD_KEY})
    assert reply.status_code == 400 and "couldn&#39;t write" in reply.text
    assert "Missing" in fresh.get("/settings").text


def test_keys_set_by_the_machine_cannot_be_changed(tmp_path, internet):
    app = make_app(tmp_path / "data", internet, ntfy_url=TOPIC, fixed=frozenset({"NTFY_URL"}))
    with TestClient(app, client=("192.168.1.20", 5000), headers=ORIGIN) as web:
        web.post("/start", data={"name": "sam", "password": "long enough pw", "again": "long enough pw"})
        assert "set by the server itself" in web.post("/settings/way", data={"name": "ntfy", "remove": "1"}).text


def test_changing_and_removing_alerts_in_settings(signed_in, app, internet):
    env = app.state.env_file
    signed_in.post("/settings/way", data={"name": "ntfy", "url": TOPIC, "token": "tk_abc"})
    assert read_env_file(env) == {"NTFY_URL": TOPIC, "NTFY_TOKEN": "tk_abc"}
    seen = []
    internet.replies["ntfy.sh"] = lambda r: seen.append(r.headers["authorization"]) or httpx.Response(200)
    assert "It should arrive" in signed_in.post("/alerts/test", data={"channel": "ntfy"}).text and seen == ["Bearer tk_abc"]
    signed_in.post("/settings/way", data={"name": "ntfy", "remove": "1"})
    assert read_env_file(env) == {"NTFY_URL": "", "NTFY_TOKEN": ""}
    assert signed_in.post("/alerts/test", data={"channel": "ntfy"}).status_code == 404


def test_setup_and_health_need_a_login(browser):
    for path in ("/setup", "/setup/2", "/health"):
        assert browser.get(path).url.path == "/start"
    for path in ("/setup/2", "/settings/key", "/settings/way", "/health/run"):
        assert browser.post(path, data={"key": GOOD_KEY, "name": "ntfy", "job": "sync"}).url.path == "/start"


# --- health -------------------------------------------------------------------------------------------


def test_health_page_when_all_is_well(signed_in):
    signed_in.post("/settings/steam", data={"profile": STEAM_ID})
    run_jobs(signed_in)
    text = signed_in.get("/health").text
    assert "Everything is running" in text and "Last run: just now" in text and "Version" in text
    assert "need a look" not in signed_in.get("/").text


def test_health_explains_a_failure_and_run_now_clears_it(signed_in, internet):
    signed_in.post("/setup/6")
    signed_in.post("/settings/steam", data={"profile": STEAM_ID})
    good = internet.replies["GetPlayerSummaries"]
    internet.replies["GetPlayerSummaries"] = httpx.Response(500)
    run_jobs(signed_in)
    text = signed_in.get("/health").text
    assert "need a look" in text and "having trouble" in text and "need a look" in signed_in.get("/").text
    internet.replies["GetPlayerSummaries"] = good
    assert signed_in.post("/health/run", data={"job": "sync"}).status_code == 200
    run_jobs(signed_in)
    assert "Everything is running" in signed_in.get("/health").text
    assert signed_in.post("/health/run", data={"job": "nonsense"}).status_code == 404


def test_health_states(conn, user_id):
    def job(name, next_run, running=None, outcome=None):
        conn.execute("INSERT INTO jobs (name, interval_seconds, next_run, running_since) VALUES (?, 60, ?, ?)", (name, next_run, running))
        if outcome:
            conn.execute("INSERT INTO job_runs (job, started_at, finished_at, outcome, message_key, message_args) "
                         "VALUES (?, 1, 2, ?, 'tidy.done', '{}')", (name, outcome))
    job("a", NOW + 5, outcome="ok")
    job("b", NOW + 5, outcome="failed")
    job("c", NOW + 5, running=NOW)
    job("d", NOW + 5)
    job("e", NOW - 9999, outcome="ok")
    found = health.jobs(conn, list("abcde"), NOW)
    assert [j.state for j in found] == ["fine", "trouble", "running", "waiting", "late"]
    conn.executemany("INSERT INTO source_status VALUES (?, ?, ?, ?, ?)", [
        ("w", 10, 5, "offline", None), ("x", 5, 10, "offline", None), ("y", 5, 10, "rate_limited", NOW + 60)])
    services = health.sources(conn, list("wxyz"), NOW)
    assert [s.state for s in services] == ["fine", "trouble", "resting", "unused"]
    ways = health.ways(conn, 1, [("ntfy", "", True), ("discord", "missing", True), ("other", "wrong", True), ("last", "", False)])
    assert [w.state for w in ways] == ["unused", "missing", "wrong", "off"]
    assert health.trouble(found, services, ways, True) == 4 and health.trouble([], [], [], False) == 1


def test_docker_uses_the_same_port_and_never_packs_secrets():
    from pathlib import Path
    from magpie.config import DEFAULT_PORT
    root = Path(__file__).parent.parent
    assert f"MAGPIE_PORT={DEFAULT_PORT}" in (root / "Dockerfile").read_text()
    assert f":{DEFAULT_PORT}\"" in (root / "compose.yaml").read_text()
    assert ".env" in (root / ".dockerignore").read_text().split()
