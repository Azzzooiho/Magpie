"""One polite HTTP client for every source: caching, spacing, back-off and Retry-After."""
from __future__ import annotations

import email.utils
import json
import logging
import sqlite3
import threading
import time
from typing import Any, Callable

import httpx

from magpie.config import USER_AGENT
from magpie.sources.base import SourceError

# httpx logs full URLs at INFO. Keep those out of our logs.
logging.getLogger("httpx").setLevel(logging.WARNING)

MAX_WAIT = 20  # longest pause inside one call; anything longer is remembered instead


def retry_after_seconds(value: str | None, now: float) -> int | None:
    if not value:
        return None
    value = value.strip()
    if value.isdigit():
        return int(value)
    try:
        return max(0, int(email.utils.parsedate_to_datetime(value).timestamp() - now))
    except (TypeError, ValueError):
        return None


class PoliteClient:
    def __init__(
        self,
        db: Callable[[], sqlite3.Connection],
        transport: httpx.BaseTransport | None = None,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.time,
    ):
        self._db, self._sleep, self._clock = db, sleep, clock
        self._http = httpx.Client(
            timeout=20, headers={"User-Agent": USER_AGENT}, transport=transport
        )
        self._lock = threading.Lock()
        self._last: dict[str, float] = {}

    def close(self) -> None:
        self._http.close()

    def get_json(
        self,
        source: str,
        url: str,
        params: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
        ttl: int = 0,
        spacing: float = 1.0,
        fresh: bool = False,
        not_found_ok: bool = False,
    ) -> Any:
        """GET and decode JSON. `ttl` seconds of caching; `fresh` skips reading the cache.

        `not_found_ok`: this source answers 404 with JSON when it simply doesn't know something.
        """
        params = params or {}
        key = f"{source} {url}?{json.dumps(params, sort_keys=True)}"  # headers, so keys, stay out
        conn = self._db()
        try:
            now = int(self._clock())
            if ttl and not fresh:
                row = conn.execute(
                    "SELECT body FROM http_cache WHERE key = ? AND expires_at > ?", (key, now)
                ).fetchone()
                if row:
                    return json.loads(row["body"])
            blocked = conn.execute(
                "SELECT blocked_until FROM source_status WHERE source = ?", (source,)
            ).fetchone()
            if blocked and (blocked["blocked_until"] or 0) > now:
                raise SourceError(source, "rate_limited", "Still waiting", blocked["blocked_until"])
            try:
                data = self._fetch(source, url, params, headers or {}, spacing, not_found_ok)
            except SourceError as exc:
                conn.execute(
                    "INSERT INTO source_status (source, last_error_at, last_error, blocked_until) "
                    "VALUES (?, ?, ?, ?) ON CONFLICT(source) DO UPDATE SET "
                    "last_error_at = excluded.last_error_at, last_error = excluded.last_error, "
                    "blocked_until = excluded.blocked_until",
                    (source, now, exc.code, exc.retry_at),
                )
                raise
            now = int(self._clock())
            conn.execute(
                "INSERT INTO source_status (source, last_ok) VALUES (?, ?) "
                "ON CONFLICT(source) DO UPDATE SET last_ok = excluded.last_ok, blocked_until = NULL, last_error = ''",
                (source, now),
            )
            if ttl:
                conn.execute(
                    "INSERT OR REPLACE INTO http_cache (key, body, fetched_at, expires_at) "
                    "VALUES (?, ?, ?, ?)",
                    (key, json.dumps(data, separators=(",", ":")), now, now + ttl),
                )
            return data
        finally:
            conn.close()

    def _fetch(self, source: str, url: str, params: dict, headers: dict, spacing: float,
               not_found_ok: bool = False) -> Any:
        problem = SourceError(source, "offline")
        for attempt in range(3):
            self._wait_turn(source, spacing)
            pause = 2.0 * 2**attempt
            try:
                reply = self._http.get(url, params=params, headers=headers)
            except httpx.HTTPError as exc:
                problem = SourceError(source, "offline", type(exc).__name__)
            else:
                status = reply.status_code
                if status == 429 or (status == 503 and "retry-after" in reply.headers):
                    asked = retry_after_seconds(reply.headers.get("retry-after"), self._clock())
                    wait = asked if asked is not None else 60 * 2**attempt
                    if wait > MAX_WAIT or attempt == 2:
                        raise SourceError(
                            source, "rate_limited", f"HTTP {status}", int(self._clock()) + max(wait, 1)
                        )
                    problem, pause = SourceError(source, "rate_limited", f"HTTP {status}"), wait
                elif status in (401, 403):
                    raise SourceError(source, "refused", f"HTTP {status}")
                elif status >= 500:
                    problem = SourceError(source, "server", f"HTTP {status}")
                elif status != 200 and not (status == 404 and not_found_ok):
                    # Includes redirects: these APIs never redirect when healthy.
                    raise SourceError(source, "changed", f"HTTP {status}")
                else:
                    try:
                        return reply.json()
                    except ValueError:
                        raise SourceError(source, "changed", "The reply was not JSON") from None
            if attempt < 2:
                self._sleep(pause)
        raise problem

    def _wait_turn(self, source: str, spacing: float) -> None:
        with self._lock:
            now = self._clock()
            turn = max(now, self._last.get(source, 0) + spacing)
            self._last[source] = turn
        if turn > now:
            self._sleep(turn - now)
