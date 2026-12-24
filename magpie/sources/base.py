"""What the rest of the app may ask of a data source. Swap a source by writing a new class."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol

from magpie.core.money import Money


class SourceError(Exception):
    """A source failed. `code` picks the friendly message; the text is technical detail."""

    def __init__(self, source: str, code: str, detail: str = "", retry_at: int | None = None):
        super().__init__(detail or code)
        self.source, self.code, self.detail, self.retry_at = source, code, detail, retry_at


@dataclass(frozen=True)
class Profile:
    steam_id: str
    name: str
    is_public: bool


@dataclass(frozen=True)
class OwnedGame:
    app_id: int
    title: str
    minutes_total: int
    minutes_recent: int
    last_played: int | None


@dataclass(frozen=True)
class Wish:
    app_id: int
    priority: int
    added_at: int


@dataclass(frozen=True)
class StoreGame:
    app_id: int
    title: str
    kind: str
    edition: str = ""
    release_state: str = "unknown"
    release_date: int | None = None
    is_free: bool = False
    is_early_access: bool = False
    is_adult: bool = False
    developer: str = ""
    publisher: str = ""
    description: str = ""
    cover: str = ""
    linux: bool | None = None
    deck_level: int | None = None
    player_modes: tuple[int, ...] = ()
    parent_app: int | None = None
    tags: dict[int, int] = field(default_factory=dict)
    review_percent: int | None = None
    review_total: int | None = None
    series: str = ""
    controller: int | None = None  # 2 full, 1 partial, 0 none listed
    vr_only: bool = False


@dataclass(frozen=True)
class StorePrice:
    app_id: int
    store: str
    price: Money
    regular: Money | None
    link: str
    ends_at: int | None = None


@dataclass(frozen=True)
class PriceHistoryLow:
    price: Money
    at: int


@dataclass(frozen=True)
class Listing:
    """How a game is being sold, as the store itself describes it."""

    release_state: str
    release_date: int | None
    is_free: bool
    precision: str = "year"  # how exact a future date is: day, month or year


@dataclass(frozen=True)
class PriceAnswer:
    """Everything a source knows about one game. No offers means "asked, and not for sale"."""

    offers: tuple[StorePrice, ...] = ()
    low: PriceHistoryLow | None = None
    listing: Listing | None = None


class PriceSource(Protocol):
    name: str

    def prices(self, app_ids: list[int]) -> dict[int, PriceAnswer]:
        """A game missing from the result is one the source said nothing about."""


class LibrarySource(Protocol):
    def find_profile(self, text: str) -> Profile: ...

    def owned(self, steam_id: str) -> list[OwnedGame] | None:
        """None means "could not see them", which is never the same as "owns nothing"."""

    def wishlist(self, steam_id: str) -> list[Wish] | None: ...


class StoreDataSource(Protocol):
    def details(self, app_ids: list[int], fresh: bool = False) -> dict[int, StoreGame]: ...

    def tag_names(self) -> dict[int, str]: ...

    def search(self, text: str) -> list[int]: ...


class CatalogueSource(Protocol):
    def best_reviewed(self, tag: int | None, start: int, count: int
                      ) -> tuple[list[tuple[StoreGame, StorePrice | None]], bool]:
        """Released games, best reviews first, and whether there are more."""
