"""What a way of sending alerts must offer. To add one: write a class like these and list it in
`channels()` in magpie/alerts/__init__.py."""
from __future__ import annotations

import time
from dataclasses import asdict, dataclass, field
from typing import Protocol

import httpx

from magpie.config import USER_AGENT
from magpie.sources.http import retry_after_seconds


@dataclass(frozen=True)
class Item:
    """One deal, already in words."""

    title: str
    price: str
    was: str          # "$24.99", or "" when it isn't discounted
    discount: str     # "61% off"
    store: str
    low: str
    reason: str
    verdict: str      # "Grab it, 88 of 100"
    ends: str         # "Ends within a day", or ""
    checked: str
    store_link: str
    page_link: str    # "" when the app doesn't know its own address
    image: str


@dataclass(frozen=True)
class Message:
    title: str
    intro: str = ""
    items: tuple[Item, ...] = ()
    quiet: bool = False   # no sound: digests
    words: dict[str, str] = field(default_factory=dict)  # button labels

    def as_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, body: dict) -> "Message":
        return cls(**{**body, "items": tuple(Item(**i) for i in body["items"])})


class NotSent(Exception):
    """`again`: worth another try. `unsure`: it may have arrived, so it must not be repeated."""

    def __init__(self, code: str, detail: str = "", again: bool = False, unsure: bool = False,
                 retry_at: int | None = None):
        super().__init__(detail or code)
        self.code, self.detail = code, detail
        self.again, self.unsure, self.retry_at = again, unsure, retry_at


class Channel(Protocol):
    name: str

    def problem(self) -> str:
        """"" when ready, "missing" when not set up, "wrong" when its setting can't be right."""

    def send(self, message: Message) -> None:
        """Raises NotSent unless the service confirmed it."""


def post(url: str, body: dict, headers: dict | None = None, params: dict | None = None,
         transport: httpx.BaseTransport | None = None) -> None:
    """Send once and sort out what happened. Never puts the address in an error: it is a secret."""
    try:
        with httpx.Client(timeout=20, transport=transport) as http:
            reply = http.post(url, json=body, params=params, headers={"User-Agent": USER_AGENT, **(headers or {})})
    except (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout) as exc:
        raise NotSent("offline", type(exc).__name__, again=True) from None
    except httpx.HTTPError as exc:  # it left, but no answer came back
        raise NotSent("unsure", type(exc).__name__, unsure=True) from None
    status = reply.status_code
    if status in (200, 204):
        return
    if status == 429:
        wait = retry_after_seconds(reply.headers.get("retry-after"), time.time())
        raise NotSent("busy", "HTTP 429", again=True, retry_at=int(time.time()) + (wait or 60))
    if status == 504:
        raise NotSent("unsure", "HTTP 504", unsure=True)
    if status >= 500:
        raise NotSent("server", f"HTTP {status}", again=True)
    raise NotSent("refused" if status in (401, 403, 404) else "rejected", f"HTTP {status}")


def shorten(lines: list[str], limit: int, more: str) -> str:
    """As many whole entries as fit in `limit` bytes, then "and N more"."""
    text, room = "", limit - 60
    for i, line in enumerate(lines):
        new = f"{text}\n\n{line}" if text else line
        if len(new.encode()) > room:
            return f"{text}\n\n{more.replace('#', str(len(lines) - i))}" if text else line.encode()[:room].decode(errors="ignore")
        text = new
    return text
