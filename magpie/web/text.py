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


def playtime(minutes: int | None) -> str:
    if minutes is None:
        return t("play.unknown")
    if minutes == 0:
        return t("play.none")
    if minutes < 60:
        return t("play.minutes", n=minutes)
    return t("play.hours", n=round(minutes / 60))


def day(moment: int | None) -> str:
    return time.strftime("%Y-%m-%d", time.localtime(moment)) if moment else t("time.unknown")
