"""The deal score, exactly as written in docs/deal-score.md. Whole-number maths, no surprises."""
from __future__ import annotations

from dataclasses import dataclass, field
from fractions import Fraction

from magpie.core.money import Money

LOW, DISCOUNT, TARGET = 45, 25, 30
FULL_DISCOUNT = Fraction(75, 100)
WISHED_FIT = 70
UNKNOWN_TASTE = Fraction(85, 100)
OWN_LOW_FROM, OWN_LOW_FULL = 30, 180  # days
WORDS = ((80, "grab"), (60, "good"), (35, "wait"), (0, "skip"))


@dataclass(frozen=True)
class Score:
    value: int
    word: str
    parts: tuple[tuple[str, int, int], ...]  # name, weight in percent, points out of 100
    reference: Money | None                  # the honest regular price
    discount: int                            # percent off that
    reason: tuple[str, dict]                 # a wording key and its values
    notes: tuple[tuple[str, dict], ...] = field(default=())


def _between(value) -> Fraction:
    return max(Fraction(0), min(Fraction(1), Fraction(value)))


def _round(value: Fraction) -> int:
    return int(value + Fraction(1, 2))


def percent_off(price: Money, regular: Money | None) -> int:
    """Never says 100 unless it costs nothing."""
    if not regular or regular <= price:
        return 0
    off = _round(Fraction(100 * (regular - price).minor, regular.minor))
    return 100 if price.minor == 0 else min(99, off)


def score(
    price: Money,
    claimed: Money | None,
    usual: Money | None = None,
    low: Money | None = None,
    low_is_all_time: bool = True,
    days_watched: int = 0,
    target: Money | None = None,
    fit: int | None = None,
    wished: bool = False,
) -> Score:
    """`usual` is the regular price that applied for most of the last 90 days. `target` only if the
    person set it themselves."""
    known = [m for m in (claimed, usual) if m]
    reference = min(known, key=lambda m: m.minor) if known else None
    off = Fraction((reference - price).minor, reference.minor) if reference and reference > price else Fraction(0)
    notes: list[tuple[str, dict]] = []
    parts: list[tuple[str, Fraction, Fraction]] = []

    low_weight = Fraction(LOW)
    if low and not low_is_all_time:
        ready = days_watched >= OWN_LOW_FROM
        low_weight = Fraction(LOW * min(days_watched, OWN_LOW_FULL), OWN_LOW_FULL) if ready else Fraction(0)
    if low and reference and low_weight:
        if off == 0:
            closeness = Fraction(0)  # at the regular price, whatever the record says
        elif price <= low:
            closeness = Fraction(1)
        else:
            closeness = _between(Fraction((reference - price).minor, (reference - low).minor))
        parts.append(("low", low_weight, closeness))
    if reference:
        parts.append(("discount", Fraction(DISCOUNT), _between(off / FULL_DISCOUNT)))
    if target:
        if target.minor:
            reached = _between(1 - Fraction((price - target).minor * 2, target.minor))
        else:
            reached = Fraction(price.minor == 0)
        parts.append(("target", Fraction(TARGET), reached))

    total = sum(w for _, w, _ in parts)
    value = 100 * sum(w * p for _, w, p in parts) / total if total else Fraction(0)

    effective = max(fit or 0, WISHED_FIT) if wished else fit
    if effective is None:
        value *= UNKNOWN_TASTE
        notes.append(("score.note.taste_unknown", {}))
    else:
        value *= Fraction(3, 10) + Fraction(7, 10) * min(Fraction(1), Fraction(effective, WISHED_FIT))
        if effective < 30 and value > 34:
            value = Fraction(34)
            notes.append(("score.note.bad_fit", {}))
    at_target = bool(target and price <= target)
    if not (low and low_is_all_time) and days_watched < 90 and not at_target and value > 79:
        value = Fraction(79)
        notes.append(("score.note.no_history", {}))
    if claimed and usual and usual < claimed:
        notes.insert(0, ("score.note.inflated", {"usual": usual, "claimed": claimed}))

    final = _round(value)
    percent = percent_off(price, reference)
    return Score(
        final, next(word for floor, word in WORDS if final >= floor),
        tuple((name, _round(100 * w / total), _round(100 * p)) for name, w, p in parts),
        reference, percent, _reason(price, reference, low, low_is_all_time, percent, target, at_target), tuple(notes),
    )


def _reason(price, reference, low, all_time, percent, target, at_target) -> tuple[str, dict]:
    if price.minor == 0 and reference and reference.minor:
        return "score.why.free", {}
    if at_target:
        return "score.why.target", {"target": target, "n": percent}
    if not percent:
        return "score.why.full", {}
    if not low:
        return "score.why.no_low", {"n": percent}
    if price <= low:
        return ("score.why.lowest" if all_time else "score.why.lowest_here"), {"n": percent}
    if low.minor == 0:
        return "score.why.was_free", {"n": percent}
    return ("score.why.above" if all_time else "score.why.above_here"), {"n": percent, "gap": price - low}
