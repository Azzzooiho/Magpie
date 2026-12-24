"""What the nest on the home screen shows. It only ever repeats what the page says in words."""
from __future__ import annotations

from dataclasses import dataclass

WORTH_IT = 60         # "Good price" or better
MOST = 6              # finds in the nest, and deals on the home screen
CERTAIN_FOR = 86400   # older prices than this can't answer "is anything worth buying today?"

# Where the finds lie, for 1 to 6 of them. The back row is drawn first.
SPOTS = (
    ((-30, -4),),
    ((-92, 0), (12, 0)),
    ((-128, 2), (-30, -6), (66, 4)),
    ((-32, -34), (-128, 4), (-34, 6), (62, 4)),
    ((-84, -32), (18, -32), (-138, 6), (-34, 8), (68, 6)),
    ((-100, -32), (-28, -38), (44, -32), (-142, 6), (-34, 8), (72, 6)),
)


@dataclass(frozen=True)
class Scene:
    mood: str      # good, quiet, unsure, busy or empty
    finds: tuple[dict, ...] = ()

    @property
    def awake(self) -> bool:
        return self.mood != "quiet"


def thing(w, v) -> str:
    """Each kind of deal is its own kind of treasure."""
    if w.status == "free_to_keep":
        return "coin"
    if w.own_target and w.on_target:
        return "ring"
    return "gem" if w.low and w.best.price <= w.low.price else "key"


def build(found: list, watching: int, checked_at: int | None, busy: bool, now: int,
          importing: bool = False) -> tuple[Scene, list]:
    """`found`: watched games on sale with their verdicts, best first. Returns the scene and the good deals."""
    good = [(w, v) for w, v in found if v.score.value >= WORTH_IT]
    if good:
        shown = good[:MOST]
        finds = tuple(
            {"id": w.game["id"], "title": w.game["title"], "thing": thing(w, v), "x": x, "y": y}
            for (w, v), (x, y) in zip(shown, SPOTS[len(shown) - 1]))
        return Scene("good", finds), good
    if not watching:
        return Scene("busy" if importing else "empty"), good
    if not checked_at or checked_at < now - CERTAIN_FOR:
        return Scene("busy" if busy else "unsure"), good
    return Scene("quiet"), good
