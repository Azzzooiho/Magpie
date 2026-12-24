"""Deciding what is worth telling, when, and never twice.

A sale of one game is an "episode". It opens with the first alert and ends when the sale does. While it
is open nothing is told again unless the price clearly drops further. Everything is decided from what is
saved in the database, and a message is marked "sending" before it leaves, so a crash can't repeat one.
"""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timedelta

from magpie.alerts.base import Channel, Item, Message, NotSent
from magpie.core import deals, settings, watch
from magpie.core.money import Money
from magpie.core.sync import SyncReport
from magpie.db import transaction
from magpie.web import text

DAY = 86400
DROP = 5          # percent below the told price that counts as "dropped again"
RISE = 10         # percent above the told price that counts as "that sale is over"
GROUP = 5         # more new deals than this at once become one message
GRAB = 80
GIVE_UP = DAY // 2
IMAGE = "https://shared.akamai.steamstatic.com/store_item_assets/"
RANK = ("free", "target", "new_low", "matched_low", "suggested")  # what makes the headline


# --- noticing ---------------------------------------------------------------------------------


def kinds_for(conn: sqlite3.Connection, w: watch.Watch, now: int) -> list[str]:
    """Why today's best offer deserves an alert. Empty: it doesn't."""
    if not w.best or not w.watching or w.owned:
        return []
    if w.status == "free_to_keep":
        return ["free"]
    if w.game["is_free"]:
        return []
    kinds = []
    enough = w.best.discount >= w.min_discount
    if w.on_target and (w.own_target or enough):
        kinds.append("target" if w.own_target else "suggested")
    if enough and (found := deals.record(conn, w, now)):
        kinds.append(found[0])
    return kinds


def notice(conn: sqlite3.Connection, user_id: int, now: int) -> None:
    """Compare today's offers with what was already told, and save new alerts."""
    watched = {r[0] for r in conn.execute(
        "SELECT game_id FROM watchlist WHERE user_id = ? AND state = 'watching'", (user_id,))}
    open_now = {r["game_id"]: r for r in conn.execute(
        "SELECT * FROM deal_episodes WHERE user_id = ? AND ended_at IS NULL", (user_id,))}
    for game_id in sorted(watched | set(open_now)):
        w = watch.load(conn, user_id, game_id, now)
        episode = open_now.get(game_id)
        kinds = kinds_for(conn, w, now)
        if episode:
            episode = _still_open(conn, episode, w, kinds, now)
        if not kinds or w.muted or w.snoozed:
            continue
        price = w.best.price
        if episode:
            before = set(episode["kinds"].split("|"))
            fresh_reason = {"free", "target"} & set(kinds) - before
            clear_drop = price.minor * 100 <= episode["minor"] * (100 - DROP)
            if price.minor >= episode["minor"] or not (clear_drop or fresh_reason):
                continue
            episode_id = episode["id"]
            conn.execute("UPDATE deal_episodes SET minor = ?, kinds = ? WHERE id = ?",
                         (price.minor, "|".join(sorted(before | set(kinds))), episode_id))
            # A waiting alert about the higher price is old news.
            conn.execute("UPDATE alerts SET state = 'dropped' WHERE episode_id = ? AND state = 'pending'",
                         (episode_id,))
        else:
            episode_id = conn.execute(
                "INSERT INTO deal_episodes (user_id, game_id, started_at, minor, currency, kinds) "
                "VALUES (?, ?, ?, ?, ?, ?)", (user_id, game_id, now, price.minor, price.currency, "|".join(kinds)),
            ).lastrowid
        conn.execute(
            "INSERT INTO alerts (user_id, game_id, episode_id, kinds, minor, currency, urgent, "
            "created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (user_id, game_id, episode_id, "|".join(kinds), price.minor, price.currency,
             _urgent(conn, user_id, w, kinds, now), now),
        )


def _still_open(conn, episode, w: watch.Watch, kinds: list[str], now: int):
    """Close the episode when its sale is over. An unknown price is not proof of that."""
    ended = not w.watching or not any(o.allowed for o in w.offers)
    if w.best and w.best.price.currency == episode["currency"]:
        risen = w.best.price.minor * 100 >= episode["minor"] * (100 + RISE) and w.best.price.minor > episode["minor"]
        if risen and kinds and _told(conn, episode["id"]):
            # Still a deal, only a smaller one: say nothing, but a new drop from here counts.
            conn.execute("UPDATE deal_episodes SET minor = ? WHERE id = ?", (w.best.price.minor, episode["id"]))
            conn.execute("UPDATE alerts SET state = 'dropped' WHERE episode_id = ? AND state = 'pending'",
                         (episode["id"],))
            return conn.execute("SELECT * FROM deal_episodes WHERE id = ?", (episode["id"],)).fetchone()
        ended = ended or risen
    if not ended:
        return episode
    conn.execute("UPDATE deal_episodes SET ended_at = ? WHERE id = ?", (now, episode["id"]))
    conn.execute("UPDATE alerts SET state = 'dropped' WHERE episode_id = ? AND state = 'pending'", (episode["id"],))
    return None


def _told(conn, episode_id: int) -> bool:
    return conn.execute("SELECT 1 FROM alerts WHERE episode_id = ? AND state IN ('told', 'only_here')",
                        (episode_id,)).fetchone() is not None


def _urgent(conn, user_id: int, w: watch.Watch, kinds: list[str], now: int) -> bool:
    """Worth its own message? Smaller deals wait for the daily digest."""
    if "free" in kinds or "target" in kinds:
        return True
    if w.priority != 2:
        return w.priority == 1
    return deals.judge(conn, user_id, w, now).score.value >= GRAB


# --- the clock --------------------------------------------------------------------------------


def _at(now: int, hour: int, days: int = 0) -> int:
    """A clock time near `now`, in the server's own time zone."""
    day = datetime.fromtimestamp(now) + timedelta(days=days)
    return int(day.replace(hour=hour, minute=0, second=0, microsecond=0).timestamp())


def quiet_until(now: int, start: int, end: int) -> int | None:
    """When quiet hours end, if it is quiet now. The same hour twice means no quiet hours."""
    hour = datetime.fromtimestamp(now).hour
    if start == end or not (start <= hour < end if start < end else hour >= start or hour < end):
        return None
    return _at(now, end) if hour < end else _at(now, end, 1)


def _number(conn, user_id: int, key: str) -> int:
    return int(settings.get(conn, user_id, key))


# --- writing messages -------------------------------------------------------------------------


def compose(conn: sqlite3.Connection, user_id: int, channels: list[Channel], now: int) -> int | None:
    """Turn waiting alerts into messages, if now is a good moment. Returns when to look again."""
    waiting = conn.execute(
        "SELECT * FROM alerts WHERE user_id = ? AND state = 'pending' ORDER BY id", (user_id,)).fetchall()
    if not waiting:
        return None
    if not channels:
        conn.execute("UPDATE alerts SET state = 'only_here' WHERE user_id = ? AND state = 'pending'", (user_id,))
        return None
    if until := quiet_until(now, _number(conn, user_id, "quiet_from"), _number(conn, user_id, "quiet_to")):
        return until

    hour = _number(conn, user_id, "digest_hour")
    slot = _at(now, hour) if _at(now, hour) <= now else _at(now, hour, -1)
    next_slot = _at(slot, hour, 1)
    good = []
    for a in waiting:
        w = watch.load(conn, user_id, a["game_id"], now)
        # Hours may have passed: only tell what is still true, with today's price.
        if (kinds_for(conn, w, now) and not w.muted and not w.snoozed
                and w.best.price.minor * 100 < a["minor"] * (100 + RISE) + 1):
            good.append((a, w, deals.judge(conn, user_id, w, now)))
        elif w.best or not w.offers:  # with only an old price we don't know, so keep waiting
            conn.execute("UPDATE alerts SET state = 'dropped' WHERE id = ?", (a["id"],))
            if not _told(conn, a["episode_id"]):  # never mentioned, so its return must count as new
                conn.execute("UPDATE deal_episodes SET ended_at = ? WHERE id = ?", (now, a["episode_id"]))
    good.sort(key=lambda g: -g[2].score.value)

    told_today = conn.execute(
        "SELECT count(*) FROM messages WHERE user_id = ? AND kind != 'digest' AND created_at >= ?",
        (user_id, _at(now, 0))).fetchone()[0]
    room = max(0, _number(conn, user_id, "daily_limit") - told_today)
    # A small deal that ends before the next digest can't wait for it.
    urgent = [g for g in good if g[0]["urgent"] or (g[1].best.ends_at or next_slot) < next_slot]
    if urgent and room:
        if len(urgent) > min(GROUP, room):
            _write(conn, user_id, "group", urgent, channels, now)
        else:
            for one in urgent:
                _write(conn, user_id, "single", [one], channels, now)
        good = [g for g in good if g not in urgent]
    if any(a["created_at"] < slot for a, _, _ in good):
        _write(conn, user_id, "digest", good, channels, now)
        good = []
    return next_slot if good else None


def _write(conn, user_id: int, kind: str, found: list, channels: list[Channel], now: int) -> None:
    base = settings.get(conn, user_id, "address")
    items = tuple(_item(conn, a, w, v, base, now) for a, w, v in found)
    words = {"store": text.t("alert.to_store", store="#"), "page": text.t("alert.to_page"),
             "more": text.t("alert.more", n="#")}
    if kind == "single":
        first = found[0][0]["kinds"].split("|")
        title = text.t(f"alert.title.{next(k for k in RANK if k in first)}", title=items[0].title)
        message = Message(title, "", items, False, words)
    else:
        message = Message(text.t(f"alert.title.{kind}", n=len(items)), text.t(f"alert.intro.{kind}"),
                          items, kind == "digest", words)
    message_id = conn.execute(
        "INSERT INTO messages (user_id, kind, body, created_at) VALUES (?, ?, ?, ?)",
        (user_id, kind, json.dumps(message.as_dict()), now)).lastrowid
    conn.executemany("INSERT INTO deliveries (message_id, channel, next_try) VALUES (?, ?, ?)",
                     [(message_id, c.name, now) for c in channels])
    conn.executemany("UPDATE alerts SET state = 'told', message_id = ? WHERE id = ?",
                     [(message_id, a["id"]) for a, _, _ in found])


def _item(conn, alert, w: watch.Watch, verdict: deals.Verdict, base: str, now: int) -> Item:
    best, score = w.best, verdict.score
    soon = best.ends_at and best.ends_at - now <= DAY
    ends = text.t("alert.ends_soon", when=text.clock(best.ends_at, now)) if soon else (
        text.t("game.ends", when=text.day(best.ends_at)) if best.ends_at else "")
    return Item(
        w.game["title"], text.t("alert.free") if best.price.minor == 0 else str(best.price),
        str(best.regular) if best.discount else "", text.t("watch.off", n=best.discount) if best.discount else "",
        best.store, text.low(w), _why(conn, alert, w, now),
        text.t("alert.verdict", word=text.t(f"word.{score.word}"), n=score.value), ends,
        text.t("watch.checked", when=text.ago(best.checked_at, now)), best.link,
        f"{base}/games/{w.game['id']}" if base else "", IMAGE + w.game["cover"] if w.game["cover"] else "",
    )


def _why(conn, alert, w: watch.Watch, now: int) -> str:
    kinds = alert["kinds"].split("|")
    if "free" in kinds:
        return text.t("alert.why.free")
    reasons = []
    if w.on_target:
        reasons.append(text.t("alert.why.target" if w.own_target else "alert.why.suggested", target=w.target))
    if found := deals.record(conn, w, now):
        here = "" if w.low and w.low.all_time else "_here"
        reasons.append(text.t(f"alert.why.{found[0]}{here}", old=found[1]))
    return " ".join(reasons) or text.t("alert.why.still")


# --- sending ----------------------------------------------------------------------------------


def deliver(conn: sqlite3.Connection, channels: list[Channel], now: int) -> tuple[int, list[str], int | None]:
    """Send what is ready. Returns how many arrived, what went wrong, and when to try again."""
    by_name, sent, problems = {c.name: c for c in channels}, 0, []
    for d in conn.execute(
        "SELECT d.*, m.body, m.created_at FROM deliveries d JOIN messages m ON m.id = d.message_id "
        "WHERE d.state = 'ready' AND d.next_try <= ? ORDER BY m.id, d.channel", (now,)
    ).fetchall():
        where = (d["message_id"], d["channel"])
        if d["channel"] not in by_name:
            _finish(conn, where, "failed", "not_set_up", now)
            continue
        conn.execute("UPDATE deliveries SET state = 'sending', attempts = attempts + 1 "
                     "WHERE message_id = ? AND channel = ?", where)
        try:
            by_name[d["channel"]].send(Message.from_dict(json.loads(d["body"])))
        except NotSent as exc:
            problems.append(exc.code)
            again = max(now + min(3600, 300 * 2 ** d["attempts"]), exc.retry_at or 0)
            if exc.again and again < d["created_at"] + GIVE_UP:
                conn.execute("UPDATE deliveries SET state = 'ready', next_try = ?, error = ? "
                             "WHERE message_id = ? AND channel = ?", (again, exc.code, *where))
                # One busy or unreachable service: don't hammer it with the rest.
                conn.execute("UPDATE deliveries SET next_try = max(next_try, ?) WHERE channel = ? "
                             "AND state = 'ready'", (again, d["channel"]))
                by_name[d["channel"]] = _Resting(exc)
            else:
                _finish(conn, where, "unsure" if exc.unsure else "failed", exc.code, now)
        else:
            sent += 1
            _finish(conn, where, "sent", "", now)
    again = conn.execute("SELECT min(next_try) FROM deliveries WHERE state = 'ready'").fetchone()[0]
    return sent, problems, again


class _Resting:
    """Stands in for a channel that just asked us to wait, for the rest of this round."""

    def __init__(self, why: NotSent):
        self._why = why

    def send(self, message: Message) -> None:
        raise NotSent(self._why.code, again=True, retry_at=self._why.retry_at)


def _finish(conn, where, state: str, error: str, now: int) -> None:
    conn.execute("UPDATE deliveries SET state = ?, error = ?, finished_at = ? WHERE message_id = ? AND channel = ?",
                 (state, error, now, *where))


def run_alerts(conn: sqlite3.Connection, channels: list[Channel], now: int) -> SyncReport:
    """One round. `channels` are the ways of sending that are set up."""
    # Only one worker sends, so anything still "sending" was cut off by a crash. It may have arrived.
    conn.execute("UPDATE deliveries SET state = 'unsure', error = 'crash', finished_at = ? "
                 "WHERE state = 'sending'", (now,))
    looks = []
    for user in conn.execute("SELECT id FROM users").fetchall():
        used = [c for c in channels if settings.get(conn, user["id"], f"use_{c.name}") == "1"]
        with transaction(conn):
            notice(conn, user["id"], now)
        with transaction(conn):
            looks.append(compose(conn, user["id"], used, now))
    sent, problems, again = deliver(conn, channels, now)
    looks = [x for x in (*looks, again) if x]
    if problems:
        return SyncReport("partial", "alerts.trouble", {"n": len(problems)}, ", ".join(problems),
                          again_at=min(looks, default=None))
    return SyncReport("ok", "alerts.sent" if sent else "alerts.nothing", {"n": sent}, again_at=min(looks, default=None))


def recent(conn: sqlite3.Connection, user_id: int, limit: int = 40) -> list[dict]:
    """What was noticed lately and what became of it, for the Alerts page."""
    rows = conn.execute(
        "SELECT a.*, g.title, g.cover FROM alerts a JOIN games g ON g.id = a.game_id "
        "WHERE a.user_id = ? ORDER BY a.id DESC LIMIT ?", (user_id, limit)).fetchall()
    found = []
    for r in rows:
        sent = conn.execute("SELECT channel, state, error, next_try, finished_at FROM deliveries WHERE message_id = ? "
                            "ORDER BY channel", (r["message_id"],)).fetchall()
        found.append({"game_id": r["game_id"], "title": r["title"], "cover": r["cover"], "at": r["created_at"],
                      "price": Money(r["minor"], r["currency"]), "kind": next(k for k in RANK if k in r["kinds"].split("|")),
                      "state": r["state"], "urgent": r["urgent"], "sent": sent})
    return found
