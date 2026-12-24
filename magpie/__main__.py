"""Command line: serve, backup, restore, stats, set-password, test-picks."""
from __future__ import annotations

import argparse
import getpass
import sys
from pathlib import Path

from magpie import db
from magpie.config import PRODUCT_NAME, VERSION, keep_old_port, load_config


def main() -> int:
    parser = argparse.ArgumentParser(prog="magpie", description=f"{PRODUCT_NAME} {VERSION}")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("serve", help="run the web app and its background worker")
    commands.add_parser("migrate", help="bring the database up to date")
    commands.add_parser("backup", help="save a copy of the database").add_argument(
        "folder", nargs="?", type=Path)
    commands.add_parser("restore", help="go back to a backup (stop the app first)").add_argument(
        "file", type=Path)
    commands.add_parser("stats", help="show memory and disk use")
    commands.add_parser("set-password", help="choose a new password if you forgot yours")
    commands.add_parser("test-picks", help="hide your most played games and see if the picks find them again")
    args = parser.parse_args()
    config = load_config()

    if args.command == "serve":
        import uvicorn

        from magpie.web.app import create_app

        uvicorn.run(create_app(config), host=config.host, port=config.port, log_level="warning",
                    access_log=False, limit_concurrency=60, server_header=False)
        return 0
    if args.command == "restore":
        try:
            saved = db.restore(args.file, config.db_path, config.backup_dir)
        except ValueError as exc:
            print(exc, file=sys.stderr)
            return 1
        print("Your data is back to how it was in that backup.")
        if saved:
            print(f"Your previous data was saved first, in {saved}.")
        return 0
    if args.command == "stats":
        return stats(config)

    if not config.db_path.exists() and args.command != "migrate":
        print(f"There is no database yet at {config.db_path}.", file=sys.stderr)
        return 1
    config.data_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    conn = db.connect(config.db_path)
    try:
        if args.command == "migrate":
            # The installer always writes a port, so an existing database without one is an older install.
            if conn.execute("PRAGMA user_version").fetchone()[0]:
                keep_old_port()
            print(f"Applied {db.migrate(conn, config.backup_dir)} database change(s).")
        elif args.command == "backup":
            print(db.backup(conn, args.folder or config.backup_dir))
        elif args.command == "set-password":
            return new_password(conn)
        elif args.command == "test-picks":
            return test_picks(conn)
    finally:
        conn.close()
    return 0


def test_picks(conn) -> int:
    import statistics
    import time

    from magpie.core import picks

    for user in conn.execute("SELECT id FROM users").fetchall():
        found = picks.hidden_game_test(conn, user["id"], int(time.time()))
        if not found:
            print("Not enough well-played games to test with yet.")
            continue
        for key, label in (("place", "Your taste"), ("popular_place", "Most reviewed first")):
            places = [r[key] for r in found]
            print(f"{label}: middle place {statistics.median(places):.0f} of {found[0]['of']}, "
                  f"in the top 100 for {sum(p <= 100 for p in places)} of {len(places)} hidden games")
    return 0


def new_password(conn) -> int:
    from magpie.web import auth

    user = conn.execute("SELECT id, name FROM users ORDER BY id LIMIT 1").fetchone()
    if not user:
        print("There is no account yet. Open the app in a browser to create one.", file=sys.stderr)
        return 1
    password = getpass.getpass(f"New password for {user['name']}: ")
    if len(password) < auth.MIN_PASSWORD or password != getpass.getpass("Again: "):
        print(f"Passwords must match and have at least {auth.MIN_PASSWORD} characters.", file=sys.stderr)
        return 1
    auth.set_password(conn, user["id"], password)
    print("Done. Every device has been signed out.")
    return 0


def stats(config) -> int:
    def size(path: Path) -> int:
        if path.is_file():
            return path.stat().st_size
        return sum(f.stat().st_size for f in path.rglob("*") if f.is_file()) if path.is_dir() else 0

    database = sum(size(Path(f"{config.db_path}{end}")) for end in ("", "-wal", "-shm"))
    print(f"Database: {database / 1e6:.1f} MB")
    print(f"Covers:   {size(config.cover_dir) / 1e6:.1f} MB")
    print(f"Backups:  {size(config.backup_dir) / 1e6:.1f} MB")
    for status in Path("/proc").glob("[0-9]*/status"):
        try:
            command = (status.parent / "cmdline").read_bytes().split(b"\0")
            if b"serve" in command and any(b"magpie" in part for part in command):
                lines = dict(l.split(":", 1) for l in status.read_text().splitlines() if ":" in l)
                print(f"Memory:   {int(lines['VmRSS'].split()[0]) / 1024:.0f} MB (process {status.parent.name})")
        except (OSError, KeyError):
            continue
    return 0


if __name__ == "__main__":
    sys.exit(main())
