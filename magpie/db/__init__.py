"""SQLite connection, transactions, migrations, backup and restore."""
from __future__ import annotations

import re
import sqlite3
import time
from contextlib import contextmanager
from importlib import resources
from pathlib import Path


class DatabaseTooNew(RuntimeError):
    pass


def connect(path: Path | str) -> sqlite3.Connection:
    conn = sqlite3.connect(str(path), isolation_level=None, timeout=15, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA synchronous = NORMAL")
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA cache_size = -2000")
    return conn


@contextmanager
def transaction(conn: sqlite3.Connection):
    """All or nothing. A crash inside leaves the database as it was."""
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield conn
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    conn.execute("COMMIT")


def migrations() -> list[tuple[int, str]]:
    found = []
    for item in resources.files("magpie.db").joinpath("migrations").iterdir():
        match = re.fullmatch(r"(\d{4})_\w+\.sql", item.name)
        if match:
            found.append((int(match.group(1)), item.read_text(encoding="utf-8")))
    return sorted(found)


def version(conn: sqlite3.Connection) -> int:
    return conn.execute("PRAGMA user_version").fetchone()[0]


def migrate(conn: sqlite3.Connection, backup_dir: Path | None = None) -> int:
    """Bring the database up to date, taking a backup first if it already holds data."""
    current = version(conn)
    available = migrations()
    latest = available[-1][0]
    if current > latest:
        raise DatabaseTooNew(
            f"The database is version {current}, but this copy of the app only knows {latest}. "
            "Update the app, or restore an older backup."
        )
    pending = [m for m in available if m[0] > current]
    if pending and current and backup_dir:
        backup(conn, backup_dir, label=f"before-v{latest}")
    for number, sql in pending:
        try:
            conn.executescript(f"BEGIN IMMEDIATE;\n{sql}\nPRAGMA user_version = {number};\nCOMMIT;")
        except BaseException:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            raise
    return len(pending)


def backup(conn: sqlite3.Connection, folder: Path, label: str = "manual") -> Path:
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    target = folder / f"magpie-{stamp}-{label}.db"
    count = 1
    while target.exists():
        count += 1
        target = folder / f"magpie-{stamp}-{label}-{count}.db"
    partial = target.with_suffix(".partial")
    copy = sqlite3.connect(partial)
    try:
        conn.backup(copy)
        copy.execute("PRAGMA journal_mode = DELETE")
    finally:
        copy.close()
    partial.chmod(0o600)
    partial.rename(target)
    return target


def check_backup(path: Path) -> int:
    """Return the schema version of a usable backup, or raise ValueError."""
    if not path.is_file():
        raise ValueError(f"There is no backup at {path}")
    try:
        conn = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)
        try:
            if conn.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                raise ValueError("This backup is damaged.")
            conn.execute("SELECT count(*) FROM users")
            return conn.execute("PRAGMA user_version").fetchone()[0]
        finally:
            conn.close()
    except sqlite3.DatabaseError as exc:
        raise ValueError("This file is not a usable backup.") from exc


def restore(source: Path, db_path: Path, backup_dir: Path) -> Path | None:
    """Replace the database with a backup. The current one is saved first. App must be stopped."""
    found = check_backup(source)
    if found > migrations()[-1][0]:
        raise ValueError("This backup comes from a newer version of the app. Update first.")
    saved = None
    db_path.parent.mkdir(parents=True, exist_ok=True)
    target = connect(db_path)
    try:
        if version(target):
            saved = backup(target, backup_dir, label="before-restore")
        origin = sqlite3.connect(f"{source.resolve().as_uri()}?mode=ro", uri=True)
        try:
            origin.backup(target)
        finally:
            origin.close()
        target.execute("PRAGMA journal_mode = WAL")
        migrate(target)
    finally:
        target.close()
    return saved
