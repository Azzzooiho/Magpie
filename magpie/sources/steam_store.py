"""Steam store data. UNOFFICIAL: Valve does not document these calls and may change them.

Everything here is cached for days, and callers must keep working on saved data when it fails.
"""
from __future__ import annotations

import json

from magpie.core.matching import edition_of, kind_from_steam
from magpie.core.money import Money
from magpie.sources.base import Listing, PriceAnswer, SourceError, StoreGame, StorePrice
from magpie.sources.http import PoliteClient

API = "https://api.steampowered.com"
NAME = "steam_store"
DAY = 86400
BATCH = 50
BEST_REVIEWED = 21  # seen by trying: the best share of positive reviews first
# Adults-only and frequent sexual content. Flag 1 ("some nudity") covers many mainstream games.
ADULT_FLAGS = {3, 4}
FULL_CONTROLLER, PARTIAL_CONTROLLER = 28, 18


def _release(item: dict) -> tuple[str, int | None]:
    release = item.get("release") or {}
    date = release.get("steam_release_date") or None
    state = "coming_soon" if release.get("is_coming_soon") else "released" if date else "unknown"
    return state, int(date) if date else None


def _precision(item: dict) -> str:
    """For "some time in 2027" Steam still sends a date: the last day of that year."""
    shown = (item.get("release") or {}).get("coming_soon_display")
    return {"date_full": "day", "date_month": "month"}.get(shown, "year")


class SteamStore:
    name = NAME

    def __init__(self, http: PoliteClient, country: str = "US", language: str = "english",
                 currency: str = "USD"):
        self._http, self._country, self._language = http, country, language
        self._currency = currency

    def _items(self, ids: list[int], wanted: dict, ttl: int = 0, fresh: bool = False) -> list[dict]:
        query = {
            "ids": [{"appid": a} for a in ids],
            "context": {"language": self._language, "country_code": self._country},
            "data_request": wanted,
        }
        data = self._http.get_json(
            NAME, f"{API}/IStoreBrowseService/GetItems/v1/",
            {"input_json": json.dumps(query, separators=(",", ":"))}, ttl=ttl, fresh=fresh,
        )
        try:
            return [i for i in data["response"]["store_items"]
                    if i.get("success") == 1 and i.get("appid") and i.get("name")]
        except (KeyError, TypeError):
            raise SourceError(NAME, "changed", "No store_items in the reply") from None

    def prices(self, app_ids: list[int]) -> dict[int, PriceAnswer]:
        """Steam's own price for exactly this app: never a bundle or a bigger edition."""
        ids = sorted(set(app_ids))
        found = {a: PriceAnswer() for a in ids}  # no page on Steam means not sold there
        for start in range(0, len(ids), BATCH):
            for item in self._items(ids[start : start + BATCH],
                                    {"include_release": True, "include_all_purchase_options": True}):
                state, date = _release(item)
                offer = self._offer(item)
                found[int(item["appid"])] = PriceAnswer(
                    (offer,) if offer else (), None,
                    Listing(state, date, bool(item.get("is_free")), _precision(item)),
                )
        return found

    def _offer(self, item: dict) -> StorePrice | None:
        best = item.get("best_purchase_option") or {}
        if (item.get("is_free") or not best.get("packageid") or best.get("is_edition")
                or best.get("must_purchase_as_set") or (best.get("included_game_count") or 0) > 1):
            return None
        try:
            final = best.get("final_price_in_cents")
            if final is None:  # Steam leaves out zeros: a missing price counts only with 100% off
                if best.get("discount_pct") != 100:
                    return None
                final = 0
            ends = [int(d["discount_end_date"]) for d in best.get("active_discounts") or []
                    if d.get("discount_end_date")]
            return StorePrice(
                int(item["appid"]), "Steam", Money(int(final), self._currency),
                Money(int(best.get("original_price_in_cents") or final), self._currency),
                f"https://store.steampowered.com/app/{int(item['appid'])}/", min(ends) if ends else None,
            )
        except (TypeError, ValueError) as exc:
            raise SourceError(NAME, "changed", f"Unreadable price: {exc}") from None

    def details(self, app_ids: list[int], fresh: bool = False) -> dict[int, StoreGame]:
        """Known games only. An app missing from the result is one Steam has no page for."""
        found: dict[int, StoreGame] = {}
        ids = sorted(set(app_ids))
        for start in range(0, len(ids), BATCH):
            wanted = {
                "include_basic_info": True, "include_release": True, "include_platforms": True,
                "include_reviews": True, "include_tag_count": 20, "include_assets": True,
            }
            for item in self._items(ids[start : start + BATCH], wanted, 3 * DAY, fresh):
                found[int(item["appid"])] = self._read(item)
        return found

    @staticmethod
    def _read(item: dict) -> StoreGame:
        info, release = item.get("basic_info") or {}, item.get("release") or {}
        platforms = item.get("platforms") or {}
        reviews = (item.get("reviews") or {}).get("summary_filtered") or {}
        assets = item.get("assets") or {}
        state, date = _release(item)
        cover = ""
        if assets.get("asset_url_format") and assets.get("header"):
            cover = assets["asset_url_format"].replace("${FILENAME}", assets["header"])
        pads = (item.get("categories") or {}).get("controller_categoryids") or ()
        parent = (item.get("related_items") or {}).get("parent_appid")
        names = lambda people: ", ".join(p.get("name", "") for p in people or [])  # noqa: E731
        return StoreGame(
            app_id=int(item["appid"]),
            title=item["name"].strip(),
            kind=kind_from_steam(item.get("type")),
            edition=edition_of(item["name"]),
            release_state=state,
            release_date=date,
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
            series=((info.get("franchises") or [{}])[0].get("name") or "").strip(),
            controller=(2 if FULL_CONTROLLER in pads else 1 if PARTIAL_CONTROLLER in pads else 0)
            if item.get("categories") else None,
            vr_only=bool((platforms.get("vr_support") or {}).get("vrhmd_only")),
            review_percent=reviews.get("percent_positive") if reviews.get("review_count") else None,
            review_total=reviews.get("review_count") or None,
        )

    def sample(self, pages: int = 8, size: int = 500, min_reviews: int = 50) -> dict[int, dict[int, int]]:
        """Tags of ordinary released games, spread evenly from A to Z so it isn't a popularity list."""
        found, total = {}, 0
        for page in range(pages):
            query = {
                "query": {"start": total * page // pages, "count": size, "sort": 1, "filters": {
                    "released_only": True, "type_filters": {"include_games": True}}},
                "context": {"language": self._language, "country_code": self._country},
                "data_request": {"include_tag_count": 20, "include_reviews": True},
            }
            data = self._http.get_json(
                NAME, f"{API}/IStoreQueryService/Query/v1/",
                {"input_json": json.dumps(query, separators=(",", ":"))}, spacing=2,
            )
            try:
                total = int(data["response"]["metadata"]["total_matching_records"])
                for item in data["response"]["store_items"]:
                    reviews = (item.get("reviews") or {}).get("summary_filtered") or {}
                    if item.get("appid") and item.get("tags") and (reviews.get("review_count") or 0) >= min_reviews:
                        found[int(item["appid"])] = {
                            int(t["tagid"]): int(t.get("weight") or 0) for t in item["tags"]}
            except (KeyError, TypeError, ValueError):
                raise SourceError(NAME, "changed", "No games in the query reply") from None
        return found

    def best_reviewed(self, tag: int | None, start: int, count: int
                      ) -> tuple[list[tuple[StoreGame, StorePrice | None]], bool]:
        filters: dict = {"released_only": True, "type_filters": {"include_games": True}}
        if tag:
            filters["tagids_must_match"] = [{"tagids": [str(tag)]}]
        query = {
            "query": {"start": start, "count": count, "sort": BEST_REVIEWED, "filters": filters},
            "context": {"language": self._language, "country_code": self._country},
            "data_request": {
                "include_basic_info": True, "include_release": True, "include_platforms": True,
                "include_reviews": True, "include_tag_count": 20, "include_assets": True},
        }
        data = self._http.get_json(
            NAME, f"{API}/IStoreQueryService/Query/v1/",
            {"input_json": json.dumps(query, separators=(",", ":"))}, spacing=2,
        )
        try:
            total = int(data["response"]["metadata"]["total_matching_records"])
            items = [i for i in data["response"].get("store_items") or [] if i.get("appid") and i.get("name")]
            return [(self._read(i), self._offer(i)) for i in items], start + count < total
        except (KeyError, TypeError, ValueError):
            raise SourceError(NAME, "changed", "No games in the query reply") from None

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
