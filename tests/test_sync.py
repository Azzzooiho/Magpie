import httpx
import pytest
from conftest import KEY, NOW, STEAM_ID, sample

from magpie import db
from magpie.core import games, settings
from magpie.core.sync import run_sync
from magpie.jobs.worker import Job, Worker
from magpie.sources.base import SourceError
from magpie.sources.steam_store import SteamStore
from magpie.sources.steam_web import SteamWeb


@pytest.fixture
def sync(conn, http, user_id):
    settings.put(conn, user_id, "steam_id", STEAM_ID)
    return lambda now=NOW: run_sync(conn, user_id, SteamWeb(http, KEY), SteamStore(http), now)


def titles(conn, table="library", where="1"):
    return {r[0] for r in conn.execute(
        f"SELECT g.title FROM {table} x JOIN games g ON g.id = x.game_id WHERE {where}")}


def game_id(conn, app_id):
    return games.find_by_app(conn, app_id)


def owned(count):
    return {"response": {"games": [
        {"appid": 1000 + i, "name": f"Game {i}", "playtime_forever": i} for i in range(count)]}}


def test_first_sync(sync, conn):
    report = sync()
    assert (report.outcome, report.args) == ("ok", {"owned": 4, "wished": 2, "moved": 0})
    assert "Valheim" in titles(conn)
    row = conn.execute("SELECT * FROM library WHERE game_id = ?", (game_id(conn, 892970),)).fetchone()
    assert (row["minutes_total"], row["minutes_recent"]) == (3000, 90)
    assert conn.execute("SELECT count(*) FROM game_tags").fetchone()[0] > 20


def test_syncing_twice_adds_nothing(sync, conn):
    sync()
    before = [conn.execute(f"SELECT count(*) FROM {t}").fetchone()[0]
              for t in ("games", "library", "watchlist", "match_issues")]
    sync(NOW + 60)
    after = [conn.execute(f"SELECT count(*) FROM {t}").fetchone()[0]
             for t in ("games", "library", "watchlist", "match_issues")]
    assert before == after


def test_a_game_without_a_store_page_needs_a_look_once(sync, conn, user_id):
    sync()
    issue = conn.execute("SELECT * FROM match_issues").fetchone()
    assert issue["game_id"] == game_id(conn, 999999999) and issue["reason"] == "no_store_page"
    assert "Vanished Game" in titles(conn)
    games.set_kind(conn, user_id, issue["game_id"], "game", NOW)
    sync(NOW + 30 * 86400)
    assert conn.execute("SELECT count(*) FROM match_issues WHERE resolved_at IS NULL").fetchone()[0] == 0
    assert conn.execute("SELECT kind FROM games WHERE id = ?", (issue["game_id"],)).fetchone()[0] == "game"


def test_private_profile_changes_nothing(sync, conn, internet):
    sync()
    internet.replies["GetPlayerSummaries"] = sample("profile_private.json")
    assert sync().message == "sync.private_profile"
    assert len(titles(conn)) == 4


def test_hidden_library_keeps_games_but_still_reads_the_wishlist(sync, conn, internet):
    sync()
    internet.replies["GetOwnedGames"] = {"response": {}}
    internet.replies["GetWishlist"] = {"response": {"items": [{"appid": 413150}, {"appid": 9000001}]}}
    report = sync()
    assert (report.outcome, report.message) == ("partial", "sync.library_hidden")
    assert conn.execute("SELECT count(*) FROM library WHERE missing_since IS NULL").fetchone()[0] == 4


def test_empty_wishlist_keeps_the_known_one(sync, conn, internet):
    sync()
    internet.replies["GetWishlist"] = {"response": {}}
    assert sync().message == "sync.wishlist_hidden"
    assert len(titles(conn, "watchlist", "state = 'watching'")) == 2


def test_never_seen_wishlist_is_reported_honestly(sync, internet):
    internet.replies["GetWishlist"] = {"response": {}}
    assert sync().message == "sync.done_no_wishlist"


def test_big_drop_waits_for_a_yes(sync, conn, internet, user_id):
    internet.replies["GetOwnedGames"] = owned(10)
    sync()
    internet.replies["GetOwnedGames"] = owned(3)
    report = sync(NOW + 5)
    assert (report.message, report.args) == ("sync.library_shrank", {"before": 10, "now": 3})
    count = lambda: conn.execute(  # noqa: E731
        "SELECT count(*) FROM library WHERE missing_since IS NULL").fetchone()[0]
    assert count() == 10
    settings.put(conn, user_id, "accept_library_drop", "3")
    assert sync(NOW + 9).outcome == "ok" and count() == 3
    assert conn.execute("SELECT count(*) FROM library").fetchone()[0] == 10  # marked, never deleted
    assert settings.get(conn, user_id, "accept_library_drop") == ""


def test_wishlist_game_that_becomes_owned_stops_being_watched(sync, conn, internet):
    sync()
    bought = sample("owned.json")
    bought["response"]["games"].append({"appid": 9000001, "name": "Example Rails", "playtime_forever": 0})
    internet.replies["GetOwnedGames"] = bought
    assert sync().args["moved"] == 1
    assert "Example Rails" in titles(conn) and "Example Rails" not in titles(conn, "watchlist", "state = 'watching'")


def test_manual_games_survive_every_sync(sync, conn, http, user_id):
    info = SteamStore(http).details([1086940])[9000001]
    games.add_owned_by_hand(conn, user_id, info, NOW)
    sync()
    sync(NOW + 86400)
    row = conn.execute("SELECT * FROM library WHERE source = 'manual'").fetchone()
    assert row["game_id"] == game_id(conn, 9000001) and row["missing_since"] is None
    state = "SELECT state FROM watchlist WHERE game_id = ?"
    assert conn.execute(state, (row["game_id"],)).fetchone()[0] == "owned"
    games.remove_owned_by_hand(conn, user_id, row["game_id"], NOW)
    assert conn.execute(state, (row["game_id"],)).fetchone()[0] == "watching"


def test_store_outage_still_brings_games_in(sync, conn, internet):
    internet.replies["GetItems"] = httpx.Response(500)
    report = sync()
    assert (report.outcome, report.message) == ("partial", "sync.store_unavailable")
    assert "Valheim" in titles(conn)
    assert not conn.execute("SELECT 1 FROM match_issues").fetchone()  # unknown isn't "delisted"
    internet.replies["GetItems"] = sample("store_items.json")
    assert sync(NOW + 60).outcome == "ok"
    assert conn.execute("SELECT kind FROM games WHERE title = 'Valheim'").fetchone()[0] == "game"


def test_a_crash_while_saving_changes_nothing(sync, conn, monkeypatch):
    monkeypatch.setattr(games, "stop_watching_owned", lambda *a: 1 / 0)
    with pytest.raises(ZeroDivisionError):
        sync()
    assert conn.execute("SELECT count(*) FROM games").fetchone()[0] == 0


# --- the worker --------------------------------------------------------------------------------

def make_worker(db_path, clock, run):
    return Worker(lambda: db.connect(db_path), [Job("sync", 86400, run)], clock)


def test_worker_reruns_a_job_cut_short_by_a_crash(db_path, conn, clock):
    from magpie.core.sync import SyncReport
    ran = []

    class PowerCut(BaseException):
        pass

    def cut(*_):
        raise PowerCut

    first = make_worker(db_path, clock, cut)
    first.prepare()
    with pytest.raises(PowerCut):
        first.run_due()
    second = make_worker(db_path, clock, lambda *_: ran.append(1) or SyncReport())
    second.prepare()
    second.run_due()
    assert ran == [1]
    assert [r[0] for r in conn.execute("SELECT outcome FROM job_runs ORDER BY id")] == ["interrupted", "ok"]


def test_worker_does_not_repeat_finished_work_after_a_restart(db_path, clock):
    from magpie.core.sync import SyncReport
    ran = []
    for _ in range(2):
        worker = make_worker(db_path, clock, lambda *_: ran.append(1) or SyncReport())
        worker.prepare()
        worker.run_due()
    assert ran == [1]


def test_worker_backs_off_and_respects_the_source(db_path, conn, clock):
    problem = SourceError("steam_web", "server", "HTTP 500")

    def fail(*_):
        raise problem

    worker = make_worker(db_path, clock, fail)
    worker.prepare()
    next_run = lambda: conn.execute("SELECT next_run FROM jobs").fetchone()[0] - clock.now  # noqa: E731
    waits = []
    for _ in range(3):
        worker.run_due()
        waits.append(next_run())
        clock.now += waits[-1]
    assert waits == [900, 1800, 3600]
    problem = SourceError("steam_web", "rate_limited", "HTTP 429", int(clock.now) + 20000)
    worker.run_due()
    assert next_run() == 20000
    row = conn.execute("SELECT * FROM job_runs ORDER BY id DESC").fetchone()
    assert (row["outcome"], row["message_key"]) == ("failed", "error.rate_limited")


def test_sync_now_during_a_run_is_not_lost(db_path, conn, clock):
    from magpie.core.sync import SyncReport
    ran = []

    def run(*_):
        ran.append(1)
        if len(ran) == 1:
            worker.run_soon("sync")
        return SyncReport()

    worker = make_worker(db_path, clock, run)
    worker.prepare()
    worker.run_due()
    worker.run_due()
    worker.run_due()
    assert len(ran) == 2
