"""Game covers, fetched once and served from here so the browser contacts nobody else."""
from __future__ import annotations

import hashlib
import os
import re
import threading
import time
from pathlib import Path

import httpx

from magpie.config import USER_AGENT

HOST = "https://shared.akamai.steamstatic.com/store_item_assets/"
MAX_FILE = 2_000_000
MAX_TOTAL = 150_000_000


class Covers:
    def __init__(self, folder: Path, transport: httpx.BaseTransport | None = None):
        self._folder, self._transport = folder, transport
        self._failed: dict[str, float] = {}
        self._slots = threading.Semaphore(3)

    def get(self, path: str) -> Path | None:
        if not re.fullmatch(r"steam/apps/[\w./-]+\.jpg(\?t=\d+)?", path) or ".." in path:
            return None
        target = self._folder / (hashlib.sha256(path.encode()).hexdigest()[:32] + ".jpg")
        if target.is_file():
            return target
        if self._failed.get(path, 0) > time.time() - 600:
            return None
        with self._slots:
            if target.is_file():
                return target
            data = self._download(path)
        if data is None:
            if len(self._failed) > 500:
                self._failed.clear()
            self._failed[path] = time.time()
            return None
        self._folder.mkdir(parents=True, exist_ok=True)
        partial = target.with_suffix(f".{threading.get_ident()}.partial")
        partial.write_bytes(data)
        os.replace(partial, target)
        return target

    def _download(self, path: str) -> bytes | None:
        try:
            with httpx.stream(
                "GET", HOST + path, timeout=10, headers={"User-Agent": USER_AGENT},
            ) if self._transport is None else httpx.Client(transport=self._transport).stream(
                "GET", HOST + path
            ) as reply:
                if reply.status_code != 200 or not reply.headers.get("content-type", "").startswith("image/"):
                    return None
                data = b""
                for chunk in reply.iter_bytes():
                    data += chunk
                    if len(data) > MAX_FILE:
                        return None
                return data
        except httpx.HTTPError:
            return None

    def trim(self) -> int:
        """Delete the oldest covers once the folder grows past its limit."""
        if not self._folder.is_dir():
            return 0
        files = sorted(self._folder.glob("*.jpg"), key=lambda f: f.stat().st_mtime, reverse=True)
        total = removed = 0
        for file in files:
            total += file.stat().st_size
            if total > MAX_TOTAL:
                file.unlink(missing_ok=True)
                removed += 1
        return removed
