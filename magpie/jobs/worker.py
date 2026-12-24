"""The one background worker. Schedules live in the database, so restarts lose nothing."""
from __future__ import annotations

import json
import logging
import sqlite3
import threading
import time
from dataclasses import dataclass
from typing import Callable

from magpie.core.sync import SyncReport
from magpie.sources.base import SourceError

log = logging.getLogger("magpie.worker")


@dataclass(frozen=True)
class Job:
    name: str
    every: int | Callable[[sqlite3.Connection], int]
    run: Callable[[sqlite3.Connection, int], SyncReport]
    first_delay: int = 0

    def seconds(self, conn: sqlite3.Connection) -> int:
        return self.every(conn) if callable(self.every) else self.every


class Worker:
    def __init__(self, db: Callable[[], sqlite3.Connection], jobs: list[Job], clock=time.time):
        self._db, self._clock = db, clock
        self.jobs = {j.name: j for j in jobs}
        self._wake, self._stop = threading.Event(), threading.Event()
        self._thread: threading.Thread | None = None

    def prepare(self) -> None:
        """Register jobs, and requeue anything a crash or restart cut short."""
        conn, now = self._db(), int(self._clock())
        try:
            for job in self.jobs.values():
                conn.execute(
                    "INSERT INTO jobs (name, interval_seconds, next_run) VALUES (?, ?, ?) "
                    "ON CONFLICT(name) DO UPDATE SET interval_seconds = excluded.interval_seconds",
                    (job.name, job.seconds(conn), now + job.first_delay),
                )
            conn.execute(
                "UPDATE job_runs SET outcome = 'interrupted', finished_at = ?, "
                "message_key = 'job.interrupted' WHERE outcome = 'running'", (now,),
            )
            conn.execute(
                "UPDATE jobs SET next_run = ?, running_since = NULL WHERE running_since IS NOT NULL",
                (now,),
            )
        finally:
            conn.close()

    def start(self) -> None:
        self.prepare()
        self._thread = threading.Thread(target=self._loop, name="worker", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()
        if self._thread:
            self._thread.join(timeout=25)

    @property
    def alive(self) -> bool:
        return bool(self._thread and self._thread.is_alive())

    def run_soon(self, name: str) -> None:
        conn = self._db()
        try:
            conn.execute("UPDATE jobs SET next_run = ? WHERE name = ?", (int(self._clock()), name))
        finally:
            conn.close()
        self._wake.set()

    def reschedule(self, name: str) -> None:
        """Pick up a changed interval now instead of after the next run."""
        conn = self._db()
        try:
            every = self.jobs[name].seconds(conn)
            conn.execute(
                "UPDATE jobs SET interval_seconds = ?, next_run = min(next_run, ?) WHERE name = ?",
                (every, int(self._clock()) + every, name),
            )
        finally:
            conn.close()
        self._wake.set()

    def _loop(self) -> None:
        while not self._stop.is_set():
            self._wake.clear()
            pause = 60.0
            try:
                pause = self.run_due()
            except Exception:  # keep the worker alive whatever happens
                log.exception("The worker hit an unexpected problem")
            self._wake.wait(pause)

    def run_due(self) -> float:
        """Run every job that is due. Returns how long to rest."""
        conn = self._db()
        try:
            due = conn.execute(
                "SELECT name FROM jobs WHERE next_run <= ? ORDER BY next_run", (int(self._clock()),)
            ).fetchall()
            for row in due:
                if row["name"] in self.jobs and not self._stop.is_set():
                    self._run(conn, self.jobs[row["name"]])
            names = ",".join("?" * len(self.jobs))
            soonest = conn.execute(
                f"SELECT min(next_run) FROM jobs WHERE name IN ({names})", list(self.jobs)
            ).fetchone()[0]
            return min(300.0, max(1.0, (soonest or 0) - self._clock()))
        finally:
            conn.close()

    def _run(self, conn: sqlite3.Connection, job: Job) -> None:
        began, every = int(self._clock()), job.seconds(conn)
        # Schedule the next run first: a "Sync now" during this run is then never lost.
        conn.execute(
            "UPDATE jobs SET running_since = ?, next_run = ?, interval_seconds = ? WHERE name = ?",
            (began, began + every, every, job.name),
        )
        run_id = conn.execute(
            "INSERT INTO job_runs (job, started_at) VALUES (?, ?)", (job.name, began)
        ).lastrowid
        retry_at, failed = None, False
        try:
            report = job.run(conn, began)
        except SourceError as exc:
            failed, retry_at = True, exc.retry_at
            report = SyncReport("failed", f"error.{exc.code}", {"source": exc.source}, str(exc))
        except Exception as exc:
            log.exception("Job %s failed", job.name)
            failed = True
            report = SyncReport("failed", "error.unexpected", {}, f"{type(exc).__name__}: {exc}")
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        ended = int(self._clock())
        conn.execute(
            "UPDATE job_runs SET finished_at = ?, outcome = ?, message_key = ?, message_args = ?, "
            "detail = ? WHERE id = ?",
            (ended, report.outcome, report.message, json.dumps(report.args), report.detail[:500], run_id),
        )
        if failed or report.retry:
            retry_at = retry_at or report.again_at
            failures = conn.execute(
                "SELECT failures FROM jobs WHERE name = ?", (job.name,)
            ).fetchone()[0]
            wait = min(every, 900 * 2 ** min(failures, 6))
            conn.execute(
                "UPDATE jobs SET running_since = NULL, failures = failures + 1, "
                "next_run = min(next_run, ?) WHERE name = ?",
                (max(ended + wait, retry_at or 0), job.name),
            )
        else:
            soonest = max(report.again_at, ended + 300) if report.again_at else ended + every
            conn.execute(
                "UPDATE jobs SET running_since = NULL, failures = 0, next_run = min(next_run, ?) "
                "WHERE name = ?", (soonest, job.name),
            )
