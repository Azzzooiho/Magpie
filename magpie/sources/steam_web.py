"""Official Steam Web API: profile, library, playtime and wishlist."""
from __future__ import annotations

import re

from magpie.sources.base import OwnedGame, Profile, SourceError, Wish
from magpie.sources.http import PoliteClient

BASE = "https://api.steampowered.com"
NAME = "steam_web"


def read_profile_text(text: str) -> tuple[str, str]:
    """Turn a link, an ID or a custom name into ('id' | 'name', value)."""
    text = text.strip()
    match = re.search(r"steamcommunity\.com/(profiles|id)/([^/?#\s]+)", text, re.I)
    if match:
        kind = "id" if match.group(1).lower() == "profiles" else "name"
        value = match.group(2)
    else:
        kind, value = ("id" if re.fullmatch(r"7656\d{13}", text) else "name"), text
    ok = re.fullmatch(r"7656\d{13}", value) if kind == "id" else re.fullmatch(r"[\w-]{2,64}", value)
    if not ok:
        raise SourceError(NAME, "bad_profile", "Not a Steam profile address")
    return kind, value


class SteamWeb:
    def __init__(self, http: PoliteClient, key: str):
        self._http, self._key = http, key

    @property
    def ready(self) -> bool:
        return bool(self._key)

    def use(self, key: str) -> None:
        """Swap the key without a restart."""
        self._key = key

    def check(self) -> None:
        """Raises SourceError unless Steam accepts the key. Asks about Steam's own example profile."""
        self._get("ISteamUser/GetPlayerSummaries/v2", steamids="76561197960435530")

    def _get(self, method: str, **params):
        if not self._key:
            raise SourceError(NAME, "no_key")
        # The key goes in a header, never in the URL.
        data = self._http.get_json(
            NAME, f"{BASE}/{method}/", params, {"x-webapi-key": self._key}
        )
        body = data.get("response") if isinstance(data, dict) else None
        if not isinstance(body, dict):
            raise SourceError(NAME, "changed", f"Unexpected reply from {method}")
        return body

    def find_profile(self, text: str) -> Profile:
        kind, value = read_profile_text(text)
        if kind == "name":
            found = self._get("ISteamUser/ResolveVanityURL/v1", vanityurl=value)
            if found.get("success") != 1:
                raise SourceError(NAME, "no_profile", "Steam does not know this name")
            value = str(found["steamid"])
        players = self._get("ISteamUser/GetPlayerSummaries/v2", steamids=value).get("players") or []
        if not players:
            raise SourceError(NAME, "no_profile", "Steam does not know this ID")
        return Profile(
            value, players[0].get("personaname", ""), players[0].get("communityvisibilitystate") == 3
        )

    def owned(self, steam_id: str) -> list[OwnedGame] | None:
        body = self._get(
            "IPlayerService/GetOwnedGames/v1",
            steamid=steam_id,
            include_appinfo="true",
            include_played_free_games="true",
        )
        games = body.get("games")
        if not games:
            return None  # hidden, or a hiccup. Steam gives no way to tell, so claim nothing.
        return [
            OwnedGame(
                int(g["appid"]),
                g.get("name") or f"Steam app {g['appid']}",
                int(g.get("playtime_forever") or 0),
                int(g.get("playtime_2weeks") or 0),
                int(g.get("rtime_last_played") or 0) or None,
            )
            for g in games
        ]

    def wishlist(self, steam_id: str) -> list[Wish] | None:
        # Without a key this answers with an empty list instead of an error, so always send it.
        items = self._get("IWishlistService/GetWishlist/v1", steamid=steam_id).get("items")
        if not items:
            return None
        return [
            Wish(int(i["appid"]), int(i.get("priority") or 0), int(i.get("date_added") or 0))
            for i in items
        ]
