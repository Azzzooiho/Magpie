import sqlite3

import pytest

from magpie import db
from magpie.config import load_config
from magpie.core.matching import edition_of, kind_from_steam
from magpie.core.money import CurrencyMismatch, Money
from magpie.web.text import _words, t


@pytest.mark.parametrize("text, minor", [("23.99", 2399), ("0", 0), ("1.1", 110), ("5", 500)])
def test_money_is_read_exactly(text, minor):
    assert Money.parse(text, "USD") == Money(minor, "USD")


@pytest.mark.parametrize("text", ["1.999", "abc", "", "NaN", "Infinity"])
def test_money_refuses_what_it_cannot_hold(text):
    with pytest.raises(ValueError):
        Money.parse(text, "USD")


def test_money_never_mixes_currencies_or_floats():
    for action in (lambda a, b: a + b, lambda a, b: a < b, lambda a, b: a >= b):
        with pytest.raises(CurrencyMismatch):
            action(Money(1, "USD"), Money(1, "EUR"))
    with pytest.raises(TypeError):
        Money(1.5, "USD")
    assert Money(1, "USD") != Money(1, "EUR")
    assert str(Money(123456, "USD")) == "$1,234.56"
    assert str(Money(500, "JPY")) == "500 JPY"


@pytest.mark.parametrize("title, edition", [
    ("Frostpunk: Game of the Year Edition", "Game of the Year Edition"),
    ("Some Game GOTY", "GOTY"),
    ("Anno 1800 Gold Edition", "Gold Edition"),
    ("Black Gold", ""),
    ("Valheim", ""),
])
def test_editions(title, edition):
    assert edition_of(title) == edition


def test_unknown_steam_types_are_never_called_a_game():
    assert kind_from_steam(0) == "game"
    assert kind_from_steam(4) == "dlc"
    assert kind_from_steam(None) == kind_from_steam(77) == "unknown"


def test_env_file_and_key_stays_out_of_repr(tmp_path, monkeypatch):
    (tmp_path / ".env").write_text("# note\nSTEAM_API_KEY='abc123'\nMAGPIE_PORT=9000\n")
    monkeypatch.setenv("MAGPIE_ENV_FILE", str(tmp_path / ".env"))
    monkeypatch.delenv("STEAM_API_KEY", raising=False)
    config = load_config()
    assert (config.steam_api_key, config.port) == ("abc123", 9000)
    assert "abc123" not in repr(config)


def test_wording_handles_one_and_many():
    assert t("time.hours", n=1) == "1 hour ago" and t("time.hours", n=2) == "2 hours ago"
    assert all(_words("en").values())


def test_migrating_twice_changes_nothing(tmp_path):
    conn = db.connect(tmp_path / "a.db")
    assert db.migrate(conn) == len(db.migrations()) and db.migrate(conn) == 0


def test_a_failed_migration_leaves_no_trace(tmp_path, monkeypatch):
    conn = db.connect(tmp_path / "a.db")
    db.migrate(conn)
    before = db.version(conn)
    good = db.migrations()
    monkeypatch.setattr(db, "migrations", lambda: [*good, (99, "CREATE TABLE half (x);\nBROKEN;")])
    with pytest.raises(sqlite3.OperationalError):
        db.migrate(conn, tmp_path / "backups")
    assert db.version(conn) == before
    assert not conn.execute("SELECT 1 FROM sqlite_master WHERE name = 'half'").fetchone()
    assert len(list((tmp_path / "backups").glob("*.db"))) == 1  # backup taken first


def test_a_newer_database_is_refused(tmp_path):
    conn = db.connect(tmp_path / "a.db")
    conn.execute("PRAGMA user_version = 999")
    with pytest.raises(db.DatabaseTooNew):
        db.migrate(conn)


def test_backup_and_restore_round_trip(tmp_path):
    path, folder = tmp_path / "a.db", tmp_path / "backups"
    conn = db.connect(path)
    db.migrate(conn)
    conn.execute("INSERT INTO users VALUES (1, 'before', 'x', 0)")
    copy = db.backup(conn, folder)
    conn.execute("UPDATE users SET name = 'after'")
    conn.close()
    saved = db.restore(copy, path, folder)
    names = [db.connect(p).execute("SELECT name FROM users").fetchone()[0] for p in (path, saved)]
    assert names == ["before", "after"]
    assert oct(copy.stat().st_mode)[-3:] == "600"


def test_restore_refuses_rubbish_and_keeps_current_data(tmp_path):
    path = tmp_path / "a.db"
    conn = db.connect(path)
    db.migrate(conn)
    conn.execute("INSERT INTO users VALUES (1, 'me', 'x', 0)")
    conn.close()
    (tmp_path / "bad.db").write_text("this is not a database at all" * 100)
    for bad in ("bad.db", "missing.db"):
        with pytest.raises(ValueError):
            db.restore(tmp_path / bad, path, tmp_path / "b")
    assert db.connect(path).execute("SELECT name FROM users").fetchone()[0] == "me"


def test_older_installs_keep_their_port(tmp_path, monkeypatch):
    from magpie.__main__ import main
    env = tmp_path / ".env"
    env.write_text("STEAM_API_KEY=x")
    monkeypatch.setenv("MAGPIE_ENV_FILE", str(env))
    monkeypatch.setenv("MAGPIE_DATA_DIR", str(tmp_path))
    monkeypatch.delenv("MAGPIE_PORT", raising=False)
    monkeypatch.setattr("sys.argv", ["magpie", "migrate"])
    assert load_config().port == 6247
    main()  # a brand-new database: nothing to preserve
    assert load_config().port == 6247
    main()
    main()
    assert load_config().port == 8420 and env.read_text().count("MAGPIE_PORT") == 1


def test_scripts_and_app_agree_on_the_port():
    from pathlib import Path
    from magpie.config import DEFAULT_PORT
    common = (Path(__file__).parent.parent / "scripts/common.sh").read_text()
    assert f"DEFAULT_PORT={DEFAULT_PORT} " in common
