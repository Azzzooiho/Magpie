from __future__ import annotations

import re
from urllib.parse import urlsplit

import httpx

from magpie.alerts.base import Item, Message, post, shorten


class Ntfy:
    name = "ntfy"

    def __init__(self, url: str, token: str = "", transport: httpx.BaseTransport | None = None):
        self._url, self._token, self._transport = url.rstrip("/"), token, transport

    def problem(self) -> str:
        if not self._url:
            return "missing"
        parts = urlsplit(self._url)
        good = parts.scheme in ("http", "https") and parts.hostname and re.fullmatch(
            r"(/.*)?/[A-Za-z0-9_-]{1,64}", parts.path)
        return "" if good else "wrong"

    def send(self, message: Message) -> None:
        root, topic = self._url.rsplit("/", 1)
        body: dict = {"topic": topic, "title": message.title[:200], "priority": 2 if message.quiet else 3}
        if len(message.items) == 1:
            item = message.items[0]
            body["message"] = "\n".join(x for x in (message.intro, self._lines(item, message.quiet)) if x)
            body["click"] = item.page_link or item.store_link
            body["actions"] = [
                {"action": "view", "label": label[:60], "url": url} for label, url in (
                    (message.words["store"].replace("#", item.store), item.store_link),
                    (message.words["page"], item.page_link)) if url]
        else:
            # Several games can't each have a button, so their links are written out.
            entries = [f"{self._lines(i, True)}\n{i.page_link or i.store_link}" for i in message.items]
            body["message"] = "\n\n".join(
                x for x in (message.intro, shorten(entries, 3500, message.words.get("more", ""))) if x)
        post(root + "/", body, {"Authorization": f"Bearer {self._token}"} if self._token else None,
             transport=self._transport)

    @staticmethod
    def _lines(i: Item, named: bool) -> str:
        price = i.price + (f", {i.discount}" if i.was else "")
        first = f"{i.title}: {price}, {i.store}" if named else f"{price}, {i.store}"
        return "\n".join(r for r in (first, i.ends, i.verdict, i.reason, i.low, i.checked) if r)
