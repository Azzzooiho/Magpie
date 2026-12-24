"""Telling a base game apart from DLC, demos, soundtracks, bundles and special editions."""
from __future__ import annotations

import re

# Steam's own type numbers. Checked live: 0, 4, 11, 12. The others are from community notes,
# so they only ever lead to "not a base game", never to "this is a base game".
STEAM_KINDS = {
    0: "game", 1: "demo", 2: "mod", 3: "video", 4: "dlc", 6: "software", 7: "video",
    8: "video", 9: "video", 10: "hardware", 11: "soundtrack", 12: "playtest", 13: "software",
}

# Kinds a person can pick on the "Needs a look" page.
CHOICES = ("game", "dlc", "bundle", "demo", "soundtrack", "software")

_EDITION = re.compile(
    r"\b((?:digital\s+)?(?:deluxe|gold|ultimate|complete|definitive|premium|collector'?s|"
    r"game of the year|goty|legendary|anniversary|enhanced|special|royal)(?:\s+edition)?)\s*$",
    re.I,
)
_NEEDS_WORD = {"gold", "complete", "special", "royal", "ultimate", "enhanced", "premium", "legendary",
               "anniversary", "definitive"}


def edition_of(title: str) -> str:
    """The special edition named at the end of a title, or ''. 'Black Gold' is not an edition."""
    match = _EDITION.search(title.strip())
    if not match:
        return ""
    words = match.group(1).strip()
    return "" if words.lower() in _NEEDS_WORD else words


def kind_from_steam(type_number: int | None) -> str:
    return STEAM_KINDS.get(type_number, "unknown") if type_number is not None else "unknown"
