"""All wording comes from locales/*.json. Templates and routes only use keys."""
from __future__ import annotations

import json
import time
from functools import lru_cache
from importlib import resources

from magpie.config import PRODUCT_NAME


@lru_cache
def _words(language: str) -> dict[str, str]:
    raw = resources.files("magpie").joinpath("locales", f"{language}.json").read_text(encoding="utf-8")
    return json.loads(raw)


def t(key: str, **args) -> str:
    words = _words("en")
    if args.get("n") == 1 and f"{key}.one" in words:
        key = f"{key}.one"
    return words.get(key, key).format_map({"app": PRODUCT_NAME, **args})


def ago(moment: int | None, now: float | None = None) -> str:
    if not moment:
        return t("time.never")
    seconds = int((now if now is not None else time.time()) - moment)
    if seconds < 90:
        return t("time.now")
    for size, unit in ((86400, "days"), (3600, "hours"), (60, "minutes")):
        if seconds >= size:
            return t(f"time.{unit}", n=seconds // size)
    return t("time.now")


def clock(moment: int, now: float | None = None) -> str:
    """A time today or tomorrow, by the server's clock."""
    when, today = time.localtime(moment), time.localtime(now)
    at = f"{when.tm_hour:02}:{when.tm_min:02}"
    return t("time.at" if when.tm_yday == today.tm_yday else "time.tomorrow_at", at=at)


def low(w) -> str:
    """The lowest known price of a watched game, and who vouches for it."""
    if not w.low:
        return t("low.unknown")
    if w.low.all_time and w.low.price.minor == 0:
        return t("low.free", when=day(w.low.at))
    return t("low.ever" if w.low.all_time else "low.here", price=w.low.price, when=day(w.low.at), since=day(w.since))


def playtime(minutes: int | None) -> str:
    if minutes is None:
        return t("play.unknown")
    if minutes == 0:
        return t("play.none")
    if minutes < 60:
        return t("play.minutes", n=minutes)
    return t("play.hours", n=round(minutes / 60))


def rough_day(moment: int, precision: str) -> str:
    """A future date, no more exact than it really is."""
    when = time.gmtime(moment)
    if precision == "month":
        return t("time.month", month=t(f"month.{when.tm_mon}"), year=when.tm_year)
    return day(moment) if precision == "day" else str(when.tm_year)


def day(moment: int | None) -> str:
    if not moment:
        return t("time.unknown")
    when = time.localtime(moment)
    return t("time.date", month=t(f"month.{when.tm_mon}"), day=when.tm_mday, year=when.tm_year)


def month(name: str) -> str:
    """"2026-12" in words."""
    year, number = name.split("-")
    return t("time.month", month=t(f"month.{int(number)}"), year=year)


def until(moment: int | None, now: float | None = None) -> str:
    """How long until a future moment, roughly."""
    seconds = int((moment or 0) - (now if now is not None else time.time()))
    if seconds < 60:
        return t("time.soon")
    for size, unit in ((86400, "days"), (3600, "hours"), (60, "minutes")):
        if seconds >= size:
            return t(f"time.in_{unit}", n=round(seconds / size))
    return t("time.soon")


def say(key: str, args: dict) -> str:
    """A message kept in the database, in words. Sources are kept by their short name."""
    if "source" in args:
        args = {**args, "source": t(f"source.{args['source']}")}
    return t(key, **args)
