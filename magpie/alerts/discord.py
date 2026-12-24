from __future__ import annotations

import re
from urllib.parse import urlsplit

import httpx

from magpie.alerts.base import Item, Message, post, shorten

TEAL = 0x17CDB4


def plain(text: str) -> str:
    """Game titles are other people's text: stop Discord reading them as formatting or links."""
    return re.sub(r"([\\`*_~|>\[\]()#<@:-])", r"\\\1", text)


class Discord:
    name = "discord"

    def __init__(self, url: str, transport: httpx.BaseTransport | None = None):
        self._url, self._transport = url, transport

    def problem(self) -> str:
        if not self._url:
            return "missing"
        parts = urlsplit(self._url)
        good = (parts.scheme == "https" and parts.hostname in ("discord.com", "discordapp.com")
                and re.fullmatch(r"/api/(v\d+/)?webhooks/\d+/[\w-]+/?", parts.path))
        return "" if good else "wrong"

    def send(self, message: Message) -> None:
        single = len(message.items) == 1 and not message.quiet
        embed: dict = {"title": plain(message.title)[:250], "color": TEAL}
        if single:
            item = message.items[0]
            embed["description"] = f"{message.intro}\n\n{self._lines(item, message)}".strip()
            if item.image:
                embed["image"] = {"url": item.image}
        else:
            entries = [f"**{plain(i.title)}**\n{self._lines(i, message)}" for i in message.items]
            embed["description"] = f"{message.intro}\n\n{shorten(entries, 3500, message.words.get('more', ''))}".strip()
        post(self._url, {"embeds": [embed], "allowed_mentions": {"parse": []},
                         **({"flags": 4096} if message.quiet else {})},
             params={"wait": "true"}, transport=self._transport)

    @staticmethod
    def _lines(i: Item, message: Message) -> str:
        price = f"**{plain(i.price)}**" + (f" ~~{plain(i.was)}~~ {i.discount}" if i.was else "")
        links = [f"[{message.words['store'].replace('#', i.store)}]({i.store_link})"]
        if i.page_link:
            links.append(f"[{message.words['page']}]({i.page_link})")
        rows = [f"{price} · {plain(i.store)}", i.ends, i.verdict, i.reason, i.low, i.checked, " · ".join(links)]
        return "\n".join(r for r in rows if r)
