"""Steam store data. UNOFFICIAL: Valve does not document these calls and may change them.

Everything here is cached for days, and callers must keep working on saved data when it fails.
"""
from __future__ import annotations

import json

from magpie.core.matching import edition_of, kind_from_steam
from magpie.sources.base import SourceError, StoreGame
from magpie.sources.http import PoliteClient

API = "https://api.steampowered.com"
NAME = "steam_store"
DAY = 86400
BATCH = 50
# Adults-only and frequent sexual content. Flag 1 ("some nudity") covers many mainstream games.
ADULT_FLAGS = {3, 4}


class SteamStore:
    def __init__(self, http: PoliteClient, country: str = "US", language: str = "english"):
        self._http, self._country, self._language = http, country, language

    def details(self, app_ids: list[int], fresh: bool = False) -> dict[int, StoreGame]:
        """Known games only. An app missing from the result is one Steam has no page for."""
        found: dict[int, StoreGame] = {}
        ids = sorted(set(app_ids))
        for start in range(0, len(ids), BATCH):
            query = {
                "ids": [{"appid": a} for a in ids[start : start + BATCH]],
                "context": {"language": self._language, "country_code": self._country},
                "data_request": {
                    "include_basic_info": True, "include_release": True, "include_platforms": True,
                    "include_reviews": True, "include_tag_count": 20, "include_assets": True,
                },
            }
            data = self._http.get_json(
                NAME, f"{API}/IStoreBrowseService/GetItems/v1/",
                {"input_json": json.dumps(query, separators=(",", ":"))},
                ttl=3 * DAY, fresh=fresh,
            )
            try:
                items = data["response"]["store_items"]
            except (KeyError, TypeError):
                raise SourceError(NAME, "changed", "No store_items in the reply") from None
            for item in items:
                if item.get("success") == 1 and item.get("appid") and item.get("name"):
                    found[int(item["appid"])] = self._read(item)
        return found

    @staticmethod
    def _read(item: dict) -> StoreGame:
        info, release = item.get("basic_info") or {}, item.get("release") or {}
        platforms = item.get("platforms") or {}
        reviews = (item.get("reviews") or {}).get("summary_filtered") or {}
        assets = item.get("assets") or {}
        date = release.get("steam_release_date") or None
        if release.get("is_coming_soon"):
            state = "coming_soon"
        elif date:
            state = "released"
        else:
            state = "unknown"
        cover = ""
        if assets.get("asset_url_format") and assets.get("header"):
            cover = assets["asset_url_format"].replace("${FILENAME}", assets["header"])
        parent = (item.get("related_items") or {}).get("parent_appid")
        names = lambda people: ", ".join(p.get("name", "") for p in people or [])  # noqa: E731
        return StoreGame(
            app_id=int(item["appid"]),
            title=item["name"].strip(),
            kind=kind_from_steam(item.get("type")),
            edition=edition_of(item["name"]),
            release_state=state,
            release_date=int(date) if date else None,
            is_free=bool(item.get("is_free")),
            is_early_access=bool(item.get("is_early_access") or release.get("is_early_access")),
            is_adult=bool(ADULT_FLAGS & set(item.get("content_descriptorids") or [])),
            developer=names(info.get("developers")),
            publisher=names(info.get("publishers")),
            description=info.get("short_description") or "",
            cover=cover,
            linux=bool(platforms.get("steamos_linux")) if platforms else None,
            deck_level=platforms.get("steam_deck_compat_category"),
            player_modes=tuple((item.get("categories") or {}).get("supported_player_categoryids") or ()),
            parent_app=int(parent) if parent else None,
            tags={int(t["tagid"]): int(t.get("weight") or 0) for t in item.get("tags") or []},
            review_percent=reviews.get("percent_positive") if reviews.get("review_count") else None,
            review_total=reviews.get("review_count") or None,
        )

    def tag_names(self) -> dict[int, str]:
        data = self._http.get_json(
            NAME, f"{API}/IStoreService/GetTagList/v1/", {"language": self._language}, ttl=30 * DAY
        )
        try:
            return {int(t["tagid"]): t["name"].strip() for t in data["response"]["tags"]}
        except (KeyError, TypeError):
            raise SourceError(NAME, "changed", "No tags in the reply") from None

    def search(self, text: str) -> list[int]:
        """App IDs in Steam's order. Mixed kinds: always read details() before showing them."""
        data = self._http.get_json(
            NAME, "https://store.steampowered.com/api/storesearch/",
            {"term": text, "cc": self._country, "l": self._language}, ttl=DAY,
        )
        if not isinstance(data, dict) or not isinstance(data.get("items"), list):
            raise SourceError(NAME, "changed", "No items in the search reply")
        return [int(i["id"]) for i in data["items"] if i.get("type") == "app"]
