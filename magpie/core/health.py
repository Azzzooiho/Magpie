"""How the background jobs, the outside services and the alerts are doing. Facts only; wording is in the locale."""
from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from pathlib import Path

HOUR = 3600


@dataclass(frozen=True)
class JobHealth:
    name: str
    state: str            # fine, trouble, running, waiting (never ran), late
    message: str          # locale key of what the last run said
    args: dict
    detail: str
    last_at: int | None
    good_at: int | None
    next_at: int | None


@dataclass(frozen=True)
class SourceHealth:
    name: str
    state: str            # fine, trouble, resting (asked us to wait), unused
    good_at: int | None
    error: str            # the code of the last problem, if it is newer than the last good answer
    error_at: int | None
    until: int | None


@dataclass(frozen=True)
class WayHealth:
    name: str
    state: str            # fine, trouble, unused (nothing sent yet), missing, wrong, off
    error: str
    at: int | None


def jobs(conn: sqlite3.Connection, names: list[str], now: int) -> list[JobHealth]:
    found = []
    for name in names:
        job = conn.execute("SELECT * FROM jobs WHERE name = ?", (name,)).fetchone()
        last = conn.execute("SELECT * FROM job_runs WHERE job = ? AND outcome != 'running' ORDER BY id DESC LIMIT 1",
                            (name,)).fetchone()
        good = conn.execute("SELECT max(finished_at) FROM job_runs WHERE job = ? AND outcome = 'ok'", (name,)).fetchone()[0]
        if job and job["running_since"]:
            state = "running"
        elif job and job["next_run"] < now - HOUR:
            state = "late"
        elif not last:
            state = "waiting"
        else:
            state = "fine" if last["outcome"] in ("ok", "interrupted") else "trouble"
        found.append(JobHealth(
            name, state, last["message_key"] if last else "", json.loads(last["message_args"]) if last else {},
            last["detail"] if last else "", last["finished_at"] if last else None, good, job["next_run"] if job else None))
    return found


def sources(conn: sqlite3.Connection, names: list[str], now: int) -> list[SourceHealth]:
    found = []
    for name in names:
        r = conn.execute("SELECT * FROM source_status WHERE source = ?", (name,)).fetchone()
        if not r:
            found.append(SourceHealth(name, "unused", None, "", None, None))
            continue
        broken = bool(r["last_error_at"] and r["last_error_at"] >= (r["last_ok"] or 0) and r["last_error"])
        resting = bool(r["blocked_until"] and r["blocked_until"] > now)
        found.append(SourceHealth(name, "resting" if resting else "trouble" if broken else "fine", r["last_ok"],
                                  r["last_error"] if broken or resting else "", r["last_error_at"] if broken else None,
                                  r["blocked_until"] if resting else None))
    return found


def ways(conn: sqlite3.Connection, user_id: int, setup: list[tuple[str, str, bool]]) -> list[WayHealth]:
    """`setup`: name, problem and whether it's switched on, for each way of sending alerts."""
    found = []
    for name, problem, on in setup:
        last = conn.execute(
            "SELECT d.* FROM deliveries d JOIN messages m ON m.id = d.message_id WHERE m.user_id = ? AND d.channel = ? "
            "AND d.state IN ('sent', 'unsure', 'failed') ORDER BY d.finished_at DESC, d.message_id DESC LIMIT 1",
            (user_id, name)).fetchone()
        state = problem or ("off" if not on else "unused" if not last else "fine" if last["state"] == "sent" else "trouble")
        found.append(WayHealth(name, state, last["error"] if last and state == "trouble" else "",
                               last["finished_at"] if last else None))
    return found


def trouble(job_list: list[JobHealth], source_list: list[SourceHealth], way_list: list[WayHealth], alive: bool) -> int:
    """How many things need a look. A service that asked for a pause is not a problem."""
    return (sum(j.state in ("trouble", "late") for j in job_list) + sum(s.state == "trouble" for s in source_list)
            + sum(w.state in ("trouble", "wrong") for w in way_list) + (not alive))


def memory_mb() -> int | None:
    try:
        lines = Path("/proc/self/status").read_text().splitlines()
        return round(int(next(x for x in lines if x.startswith("VmRSS")).split()[1]) / 1024)
    except (OSError, StopIteration, ValueError):
        return None


def database_mb(path: Path) -> float:
    return round(sum(f.stat().st_size for end in ("", "-wal") if (f := Path(f"{path}{end}")).exists()) / 1e6, 1)


def last_backup(folder: Path) -> int | None:
    return max((int(f.stat().st_mtime) for f in folder.glob("*.db")), default=None) if folder.is_dir() else None
