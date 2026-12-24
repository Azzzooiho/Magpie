"""CheapShark: prices in other stores and the cheapest price ever seen. US dollars only.

Its rules (https://apidocs.cheapshark.com/): free without a key, as long as people are sent to
stores through CheapShark's own links, and it must not be used to build a big catalogue. So this
class only takes the handful of games being watched or shown.
"""
from __future__ import annotations

from magpie.core.money import Money
from magpie.sources.base import PriceHistoryLow, SourceError, StorePrice
from magpie.sources.http import PoliteClient

API = "https://www.cheapshark.com/api/1.0"
NAME = "cheapshark"
CURRENCY = "USD"
MAX_GAMES = 25  # CheapShark's own limit per call

# Official or authorised sellers only. A store CheapShark adds later is ignored until listed here.
STORES = {
    "1": "Steam", "2": "GamersGate", "3": "Green Man Gaming", "7": "GOG", "13": "Ubisoft Store",
    "15": "Fanatical", "21": "WinGameStore", "23": "GameBillet", "25": "Epic Games Store",
    "27": "Gamesplanet", "30": "IndieGala", "32": "AllYouPlay", "35": "DreamGame",
}


class CheapShark:
    def __init__(self, http: PoliteClient):
        self._http = http

    def find(self, app_id: int) -> str | None:
        """CheapShark's own ID for a Steam app, matched by app ID and never by title."""
        rows = self._http.get_json(
            NAME, f"{API}/games", {"steamAppID": app_id}, ttl=7 * 86400, spacing=2
        )
        if not isinstance(rows, list):
            raise SourceError(NAME, "changed", "Expected a list of games")
        ids = {str(r["gameID"]) for r in rows if str(r.get("steamAppID")) == str(app_id)}
        return ids.pop() if len(ids) == 1 else None

    def prices(
        self, ids: dict[str, int]
    ) -> dict[int, tuple[list[StorePrice], PriceHistoryLow | None]]:
        """`ids` maps CheapShark IDs to Steam app IDs."""
        result = {}
        keys = sorted(ids)
        for start in range(0, len(keys), MAX_GAMES):
            data = self._http.get_json(
                NAME, f"{API}/games", {"ids": ",".join(keys[start : start + MAX_GAMES])},
                ttl=1800, spacing=2,
            )
            if not isinstance(data, dict):
                if data == []:
                    continue
                raise SourceError(NAME, "changed", "Expected games by ID")
            for key, game in data.items():
                app_id = ids.get(key)
                if app_id is None or str(game.get("info", {}).get("steamAppID")) != str(app_id):
                    continue
                result[app_id] = self._read(app_id, game)
        return result

    @staticmethod
    def _read(app_id: int, game: dict) -> tuple[list[StorePrice], PriceHistoryLow | None]:
        try:
            offers = [
                StorePrice(
                    app_id, STORES[d["storeID"]], Money.parse(d["price"], CURRENCY),
                    Money.parse(d["retailPrice"], CURRENCY),
                    f"https://www.cheapshark.com/redirect?dealID={d['dealID']}",
                )
                for d in game.get("deals", [])
                if d.get("storeID") in STORES
            ]
            low = game.get("cheapestPriceEver") or {}
            lowest = (
                PriceHistoryLow(Money.parse(low["price"], CURRENCY), int(low["date"]))
                if low.get("price") and low.get("date") else None
            )
        except (KeyError, ValueError) as exc:
            raise SourceError(NAME, "changed", f"Unreadable price: {exc}") from None
        return offers, lowest
