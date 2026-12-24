"""The web app: wiring, security checks and pages."""
import json
import sqlite3
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated
from urllib.parse import parse_qsl, urlencode, urlsplit

import httpx
from fastapi import Depends, FastAPI, Form, HTTPException, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, HTMLResponse, PlainTextResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from magpie import db as database
from magpie.config import PRODUCT_NAME, Config
from magpie.alerts import channels as alert_channels
from magpie.alerts.base import Message, NotSent
from magpie.core import alerts, budget, catalogue, deals, games, matching, picks, settings, taste, watch
from magpie.core.prices import ask_recheck, interval, run_prices
from magpie.core.money import Money
from magpie.core.sync import SyncReport, run_sync
from magpie.jobs.worker import Job, Worker
from magpie.sources.base import SourceError
from magpie.sources.cheapshark import CheapShark
from magpie.sources.http import PoliteClient
from magpie.sources.steam_store import SteamStore
from magpie.sources.steam_web import SteamWeb
from magpie.web import auth, chart, scene, text
from magpie.web.covers import Covers

HERE = Path(__file__).parent
CSP = (
    "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; font-src 'self'; "
    "connect-src 'self'; form-action 'self'; base-uri 'none'; frame-ancestors 'none'"
)


CHECK_HOURS = (3, 6, 12, 24)
FILTER_KEYS = ("mood", "genre", "most", "players", "controller", "linux", "since")


class NeedsLogin(Exception):
    pass


def create_app(config: Config, transport: httpx.BaseTransport | None = None) -> FastAPI:
    config.data_dir.mkdir(parents=True, exist_ok=True, mode=0o700)

    def open_db() -> sqlite3.Connection:
        return database.connect(config.db_path)

    first = open_db()
    try:
        database.migrate(first, config.backup_dir)
    finally:
        first.close()

    http = PoliteClient(open_db, transport)
    steam = SteamWeb(http, config.steam_api_key)
    store = SteamStore(http)
    shops = [store, CheapShark(http)]
    covers = Covers(config.cover_dir, transport)
    ways = alert_channels(config, transport)

    def sync_job(conn: sqlite3.Connection, now: int) -> SyncReport:
        report = SyncReport("stopped", "sync.no_profile")
        for user in conn.execute("SELECT id FROM users").fetchall():
            report = run_sync(conn, user["id"], steam, store, now)
            worker.run_soon("taste")
            worker.run_soon("prices")  # newly wished games shouldn't wait hours for a price
        return report

    def prices_job(conn: sqlite3.Connection, now: int) -> SyncReport:
        report = run_prices(conn, shops, now)
        worker.run_soon("alerts")
        return report

    def alerts_job(conn: sqlite3.Connection, now: int) -> SyncReport:
        return alerts.run_alerts(conn, [w for w in ways if not w.problem()], now)

    def taste_job(conn: sqlite3.Connection, now: int) -> SyncReport:
        problem = None
        if taste.sample_is_old(conn, now):
            try:
                fresh = store.sample()
                with database.transaction(conn):
                    taste.save_sample(conn, fresh, now)
            except SourceError as exc:
                problem = exc  # the old sample still serves
        for user in conn.execute("SELECT id FROM users").fetchall():
            with database.transaction(conn):
                taste.compute(conn, user["id"], now)
            picks.refresh_fits(conn, user["id"])
        if catalogue.due(conn, now):
            worker.run_soon("catalogue")
        if problem:
            raise problem
        return SyncReport("ok", "taste.done")

    def catalogue_job(conn: sqlite3.Connection, now: int) -> SyncReport:
        report = catalogue.run_catalogue(conn, store, now)
        for user in conn.execute("SELECT id FROM users").fetchall():
            picks.refresh_fits(conn, user["id"])
        return report

    def tidy_job(conn: sqlite3.Connection, now: int) -> SyncReport:
        conn.execute("DELETE FROM sessions WHERE expires_at < ?", (now,))
        conn.execute("DELETE FROM login_attempts WHERE at < ?", (now - 86400,))
        conn.execute("DELETE FROM http_cache WHERE expires_at < ?", (now,))
        conn.execute("DELETE FROM job_runs WHERE started_at < ?", (now - 90 * 86400,))
        old = now - 180 * 86400
        conn.execute("DELETE FROM messages WHERE created_at < ?", (old,))
        conn.execute("DELETE FROM alerts WHERE created_at < ? AND state != 'pending'", (old,))
        conn.execute("DELETE FROM deal_episodes WHERE ended_at < ?", (old,))
        picks.forget_unused(conn, now)
        covers.trim()
        return SyncReport("ok", "tidy.done")

    worker = Worker(open_db, [
        Job("sync", 86400, sync_job), Job("taste", 86400, taste_job, 30),
        Job("catalogue", 86400, catalogue_job, 120),
        Job("prices", interval, prices_job), Job("alerts", 3600, alerts_job, 60), Job("tidy", 86400, tidy_job, 3600),
    ])

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        if config.run_worker:
            worker.start()
        yield
        worker.stop()
        http.close()

    app = FastAPI(
        title=PRODUCT_NAME, docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan,
        # Never send usage data anywhere, whatever the machine's environment says.
        telemetry={"auto_configure": False, "tracing": False, "metrics": False,
                   "logs": False, "operation_spans": False},
    )
    app.state.worker, app.state.open_db = worker, open_db
    templates = Jinja2Templates(directory=str(HERE / "templates"))
    templates.env.globals.update(
        t=text.t, ago=text.ago, playtime=text.playtime, day=text.day, rough_day=text.rough_day, app_name=PRODUCT_NAME,
        every_store=watch.ALL_STORES, today=lambda: time.strftime("%Y-%m-%d"), month=text.month
    )

    # --- security -----------------------------------------------------------------------------

    @app.middleware("http")
    async def guard(request: Request, call_next):
        address = request.client.host if request.client else ""
        if not config.allow_public and not auth.is_local_address(address):
            return PlainTextResponse(text.t("error.not_local"), 403)
        if request.method not in ("GET", "HEAD") and not _same_site(request):
            return PlainTextResponse(text.t("error.cross_site"), 403)
        reply = await call_next(request)
        reply.headers["Content-Security-Policy"] = CSP
        reply.headers["X-Content-Type-Options"] = "nosniff"
        # Not "no-referrer": browsers then send "Origin: null" and our own forms get refused.
        reply.headers["Referrer-Policy"] = "same-origin"
        if not request.url.path.startswith(("/static/", "/covers/")):
            reply.headers["Cache-Control"] = "no-store"
        return reply

    def _same_site(request: Request) -> bool:
        origin = request.headers.get("origin")
        if origin:
            return urlsplit(origin).netloc == request.headers.get("host")
        return request.headers.get("sec-fetch-site") == "same-origin"

    def get_db():
        conn = open_db()
        try:
            yield conn
        finally:
            conn.close()

    Db = Annotated[sqlite3.Connection, Depends(get_db)]

    def get_user(request: Request, conn: Db) -> sqlite3.Row:
        user = auth.user_for(conn, request.cookies.get(auth.COOKIE), int(time.time()))
        if not user:
            raise NeedsLogin
        return user

    User = Annotated[sqlite3.Row, Depends(get_user)]

    @app.exception_handler(NeedsLogin)
    async def to_login(request: Request, _: NeedsLogin):
        if request.headers.get("hx-request"):
            return PlainTextResponse("", 401, headers={"HX-Redirect": "/login"})
        return RedirectResponse("/login", 303)

    @app.exception_handler(404)
    async def not_found(request: Request, _):
        return page(request, "message.html", 404, title=text.t("error.404.title"),
                    body=text.t("error.404.body"))

    @app.exception_handler(RequestValidationError)
    async def bad_form(request: Request, _):
        return page(request, "message.html", 422, title=text.t("error.form.title"),
                    body=text.t("error.form.body"))

    @app.exception_handler(500)
    async def broken(request: Request, exc: Exception):
        # Only the kind of error: its text could hold private data.
        return page(request, "message.html", 500, title=text.t("error.500.title"),
                    body=text.t("error.500.body"), detail=type(exc).__name__)

    def page(request: Request, template: str, status: int = 200, /, **context) -> HTMLResponse:
        look = request.cookies.get("look")
        return templates.TemplateResponse(
            request, template, {"look": look if look in ("light", "dark") else "", **context}, status_code=status)

    def signed_in(token: str) -> RedirectResponse:
        reply = RedirectResponse("/", 303)
        reply.set_cookie(auth.COOKIE, token, max_age=auth.SESSION_LIFE, httponly=True,
                         samesite="lax", secure=config.secure_cookie)
        return reply

    def explain(exc: SourceError) -> str:
        return text.t(f"error.{exc.code}", source=text.t(f"source.{exc.source}"))

    # --- account ------------------------------------------------------------------------------

    def has_account(conn) -> bool:
        return conn.execute("SELECT 1 FROM users").fetchone() is not None

    @app.get("/alive")
    def alive(conn: Db):
        conn.execute("SELECT 1 FROM users").fetchone()
        return PlainTextResponse("ok")

    @app.get("/start")
    def start_form(request: Request, conn: Db):
        return RedirectResponse("/login", 303) if has_account(conn) else page(request, "start.html")

    @app.post("/start")
    def start(request: Request, conn: Db, name: Annotated[str, Form()],
              password: Annotated[str, Form()], again: Annotated[str, Form()]):
        if has_account(conn):
            return RedirectResponse("/login", 303)
        name = name.strip()
        problem = (
            "start.need_name" if not 1 <= len(name) <= 40
            else "account.too_short" if len(password) < auth.MIN_PASSWORD
            else "account.too_long" if len(password) > 500
            else "account.no_match" if password != again
            else ""
        )
        if problem:
            return page(request, "start.html", 400, name=name,
                        problem=text.t(problem, n=auth.MIN_PASSWORD))
        hashed, now = auth.hash_password(password), int(time.time())
        with database.transaction(conn):
            if has_account(conn):  # two people pressing the button at once
                return RedirectResponse("/login", 303)
            user_id = conn.execute(
                "INSERT INTO users (name, password_hash, created_at) VALUES (?, ?, ?)", (name, hashed, now)
            ).lastrowid
            token = auth.new_session(conn, user_id, now)
        return signed_in(token)

    @app.get("/login")
    def login_form(request: Request, conn: Db):
        return page(request, "login.html") if has_account(conn) else RedirectResponse("/start", 303)

    @app.post("/login")
    def login(request: Request, conn: Db, name: Annotated[str, Form()], password: Annotated[str, Form()]):
        now, address = int(time.time()), request.client.host if request.client else ""
        if auth.too_many_attempts(conn, address, now):
            return page(request, "login.html", 429, name=name, problem=text.t("login.too_many"))
        token = auth.log_in(conn, name, password[:500], address, now)
        if not token:
            return page(request, "login.html", 401, name=name, problem=text.t("login.wrong"))
        return signed_in(token)

    @app.post("/logout")
    def logout(request: Request, conn: Db, user: User):
        auth.log_out(conn, request.cookies[auth.COOKIE])
        reply = RedirectResponse("/login", 303)
        reply.delete_cookie(auth.COOKIE)
        return reply

    # --- pages --------------------------------------------------------------------------------

    def job_state(conn, name: str) -> dict:
        job = conn.execute("SELECT * FROM jobs WHERE name = ?", (name,)).fetchone()
        last = conn.execute(
            "SELECT * FROM job_runs WHERE job = ? AND outcome != 'running' ORDER BY id DESC LIMIT 1", (name,)
        ).fetchone()
        good = conn.execute(
            "SELECT max(finished_at) FROM job_runs WHERE job = ? AND outcome = 'ok'", (name,)
        ).fetchone()[0]
        busy = bool(job and (job["running_since"] or job["next_run"] <= time.time()))
        state = {"busy": busy, "next": job["next_run"] if job else None, "last": last, "good": good, "message": "", "shrank": "", "now": 0}
        if last:
            args = json.loads(last["message_args"])
            if "source" in args:
                args["source"] = text.t(f"source.{args['source']}")
            state["message"] = text.t(last["message_key"], **args)
            if last["message_key"].endswith("_shrank"):
                state["shrank"], state["now"] = last["message_key"].split(".")[1], args["now"]
        return state

    def needs_count(conn, user_id: int) -> int:
        return conn.execute(
            "SELECT count(*) FROM match_issues WHERE user_id = ? AND resolved_at IS NULL", (user_id,)
        ).fetchone()[0]

    @app.get("/")
    def home(request: Request, conn: Db, user: User):
        now, prices = int(time.time()), job_state(conn, "prices")
        everything = judged(conn, user, "score")
        on_sale = [(w, v) for w, v in everything if w.best and w.best.discount and not w.muted and not w.snoozed]
        checked = max((w.checked_at or 0 for w, _ in everything), default=0)
        sync, steam_id = job_state(conn, "sync"), settings.get(conn, user["id"], "steam_id")
        importing = bool(steam_id and sync["busy"])
        picture, good = scene.build(on_sale, len(everything), checked, prices["busy"] or importing, now, importing)
        address_from(request, conn, user)
        return page(request, "home.html", user=user, here="home", scene=picture, deals=good[:scene.MOST],
                    more=len(good) - scene.MOST, near=on_sale[0] if on_sale and not good else None,
                    picks=picks.pick(conn, user["id"], now, limit=3), others=len(on_sale) - len(good), checked=checked, prices=prices,
                    budget=budget.state(conn, user["id"], now),
                    steam_id=steam_id, sync=sync, old=checked < now - scene.CERTAIN_FOR,
                    sync_trouble=sync["busy"] or not sync["last"] or sync["last"]["outcome"] != "ok",
                    needs=needs_count(conn, user["id"]))

    def judged(conn, user, sort: str) -> list:
        """Every watched game with its verdict. "score" is the one order the watchlist can't work out."""
        now = int(time.time())
        found = [(w, deals.judge(conn, user["id"], w, now))
                 for w in watch.overview(conn, user["id"], now, "sale" if sort == "score" else sort)]
        if sort == "score":
            found.sort(key=lambda pair: -(pair[1].score.value if pair[1] and pair[0].best.discount else -1))
        return found

    def address_from(request: Request, conn, user) -> None:
        """Remember how this app is reached, so alerts can link back to it. Never "localhost"."""
        host = request.url.hostname or ""
        if not settings.get(conn, user["id"], "address") and host not in ("localhost", "127.0.0.1", "::1", ""):
            settings.put(conn, user["id"], "address", f"{request.url.scheme}://{request.url.netloc}")

    def search_games(find: str) -> tuple[list | None, str]:
        if not find.strip():
            return None, ""
        try:
            order = store.search(find.strip()[:80])[:12]
            found = store.details(order)
            return [found[a] for a in order if a in found], ""
        except SourceError as exc:
            return None, explain(exc)

    @app.get("/library")
    def library(request: Request, conn: Db, user: User, find: str = ""):
        owned = conn.execute(
            """SELECT g.id, g.title, g.kind, g.edition, g.cover, max(l.minutes_total) minutes_total,
                 max(l.last_played) last_played, max(l.source = 'manual') by_hand,
                 min(l.missing_since) missing_since
               FROM library l JOIN games g ON g.id = l.game_id WHERE l.user_id = ?
               GROUP BY g.id ORDER BY max(l.minutes_total) DESC, g.title COLLATE NOCASE""", (user["id"],)
        ).fetchall()
        results, problem = search_games(find)
        return page(request, "library.html", user=user, here="library", owned=owned,
                    find=find, results=results, problem=problem, sync=job_state(conn, "sync"),
                    steam_id=settings.get(conn, user["id"], "steam_id"), needs=needs_count(conn, user["id"]))

    def look_up(request: Request, user, app_id: int):
        """The game's details, or a page that explains why there are none."""
        try:
            info = store.details([app_id]).get(app_id)
        except SourceError as exc:
            return None, page(request, "message.html", 502, user=user, title=text.t("error.title"),
                              body=explain(exc))
        return info, None if info else page(
            request, "message.html", 404, user=user, title=text.t("error.404.title"),
            body=text.t("library.no_such_game"))

    @app.post("/library/add")
    def library_add(request: Request, conn: Db, user: User, app_id: Annotated[int, Form()]):
        info, sorry = look_up(request, user, app_id)
        if sorry:
            return sorry
        with database.transaction(conn):
            games.add_owned_by_hand(conn, user["id"], info, int(time.time()))
        return RedirectResponse("/library", 303)

    @app.post("/library/remove")
    def library_remove(conn: Db, user: User, game_id: Annotated[int, Form()]):
        with database.transaction(conn):
            games.remove_owned_by_hand(conn, user["id"], game_id, int(time.time()))
        return RedirectResponse("/library", 303)

    # --- watchlist and game pages -------------------------------------------------------------

    @app.get("/watchlist")
    def watchlist(request: Request, conn: Db, user: User, sort: str = "score", find: str = ""):
        sorts = ("score", *watch.SORTS)
        sort = sort if sort in sorts else "score"
        results, problem = search_games(find)
        known = {
            int(r["external_id"]): "owned" if r["owned"] else "watching"
            for r in conn.execute(
                """SELECT e.external_id,
                     EXISTS (SELECT 1 FROM library l WHERE l.game_id = e.game_id AND l.user_id = :u) owned
                   FROM external_ids e WHERE e.source = 'steam' AND (
                     EXISTS (SELECT 1 FROM library l WHERE l.game_id = e.game_id AND l.user_id = :u)
                     OR EXISTS (SELECT 1 FROM watchlist w WHERE w.game_id = e.game_id AND w.user_id = :u
                                  AND w.state = 'watching'))""", {"u": user["id"]})
        }
        return page(request, "watchlist.html", user=user, here="watchlist", sort=sort, sorts=sorts,
                    games=judged(conn, user, sort), find=find,
                    results=results, problem=problem, known=known, prices=job_state(conn, "prices"),
                    needs=needs_count(conn, user["id"]))

    @app.post("/watchlist/add")
    def watchlist_add(request: Request, conn: Db, user: User, app_id: Annotated[int, Form()]):
        info, sorry = look_up(request, user, app_id)
        if sorry:
            return sorry
        with database.transaction(conn):
            game_id, _ = watch.add(conn, user["id"], info, int(time.time()))
        worker.run_soon("prices")
        return RedirectResponse(f"/games/{game_id}", 303)

    @app.post("/watchlist/remove")
    def watchlist_remove(conn: Db, user: User, game_id: Annotated[int, Form()]):
        watch.remove(conn, user["id"], game_id, int(time.time()))
        return RedirectResponse("/watchlist", 303)

    @app.post("/watchlist/target")
    def watchlist_target(request: Request, conn: Db, user: User, game_id: Annotated[int, Form()],
                         target: Annotated[str, Form()] = ""):
        problem, saved = save_target(conn, user, game_id, target), False
        if not problem:
            saved = True
        elif not request.headers.get("hx-request"):
            return page(request, "message.html", 400, user=user, title=text.t("error.title"), body=problem)
        if not request.headers.get("hx-request"):
            return RedirectResponse("/watchlist", 303)
        return page(request, "_target.html", w=the_game(conn, user, game_id), typed=target if problem else None,
                    problem=problem, saved=saved)

    def save_target(conn, user, game_id: int, typed: str) -> str:
        the_game(conn, user, game_id)
        try:
            amount = watch.read_price(typed, settings.get(conn, user["id"], "currency"))
        except ValueError:
            return text.t("watch.bad_price")
        watch.change(conn, user["id"], game_id, target_minor=amount.minor if amount else None,
                     target_currency=amount.currency if amount else None)
        return ""

    def the_game(conn, user, game_id: int) -> watch.Watch:
        found = watch.load(conn, user["id"], game_id, int(time.time()))
        if not found:
            raise HTTPException(404)
        return found

    def game_page(request, conn, user, game_id: int, status: int = 200, **more):
        w, now = the_game(conn, user, game_id), int(time.time())
        currency = settings.get(conn, user["id"], "currency")
        points = watch.timeline(conn, game_id, currency, w.stores)
        low_label = text.low(w)
        charts = [chart.draw(points, w.low.price if w.low else None, low_label, currency, now, width)
                  for width in (760, 360)] if points and now - points[0][0] > 86400 else []
        history = [(at, Money(p, currency) if p is not None else None) for at, p in reversed(points)]
        tags = conn.execute(
            "SELECT t.name FROM game_tags g JOIN tags t ON t.id = g.tag_id WHERE g.game_id = ? "
            "ORDER BY g.weight DESC LIMIT 8", (game_id,)).fetchall()
        app_id = conn.execute(
            "SELECT external_id FROM external_ids WHERE game_id = ? AND source = 'steam'", (game_id,)
        ).fetchone()
        return page(request, "game.html", status, user=user, here="", w=w, g=w.game,
                    fit=deals.fit_for(conn, user["id"], game_id), taste_known=taste.load(conn, user["id"]).known,
                    v=deals.judge(conn, user["id"], w, now), usual_min=int(settings.get(conn, user["id"], "min_discount")), charts=charts,
                    history=history[:40], low_label=low_label, tags=tags,
                    app_id=app_id["external_id"] if app_id else None, all_stores=watch.ALL_STORES,
                    budget=budget.state(conn, user["id"], now), similar=[] if w.owned else budget.unplayed_like(conn, user["id"], game_id),
                    review=conn.execute("SELECT * FROM reviews WHERE game_id = ?", (game_id,)).fetchone(),
                    prices=job_state(conn, "prices"), needs=needs_count(conn, user["id"]), **more)

    templates.env.globals.update(low_text=text.low, money=Money)

    @app.get("/games/{game_id}")
    def game(request: Request, conn: Db, user: User, game_id: int):
        return game_page(request, conn, user, game_id)

    @app.post("/games/{game_id}/watching")
    def game_settings(request: Request, conn: Db, user: User, game_id: int,
                      target: Annotated[str, Form()] = "", min_discount: Annotated[str, Form()] = "",
                      priority: Annotated[int, Form()] = 2, muted: Annotated[bool, Form()] = False,
                      stores: Annotated[list[str], Form()] = []):  # noqa: B006 - read only
        if problem := save_target(conn, user, game_id, target):
            return game_page(request, conn, user, game_id, 400, problem=problem, typed=target)
        chosen = frozenset(stores) & frozenset(watch.ALL_STORES)
        usual = watch.usual_stores(conn, user["id"])
        watch.change(
            conn, user["id"], game_id, priority=priority if priority in (1, 2, 3) else 2, muted=muted,
            min_discount=min(int(min_discount), 95) if min_discount.isdecimal() else None,
            stores="|".join(sorted(chosen)) if chosen and chosen != usual else None)
        return RedirectResponse(f"/games/{game_id}?saved=1", 303)

    @app.post("/games/{game_id}/snooze")
    def game_snooze(conn: Db, user: User, game_id: int, on: Annotated[bool, Form()]):
        best = the_game(conn, user, game_id).best
        watch.change(conn, user["id"], game_id, snoozed_minor=best.price.minor if on and best else None)
        return RedirectResponse(f"/games/{game_id}", 303)

    @app.get("/prices")
    def prices_box(request: Request, conn: Db, user: User):
        state = job_state(conn, "prices")
        reply = page(request, "_prices.html", prices=state)
        if not state["busy"]:
            reply.headers["HX-Refresh"] = "true"  # show the new prices
        return reply

    @app.post("/prices")
    def prices_now(request: Request, conn: Db, user: User):
        ask_recheck(conn, int(time.time()))
        worker.run_soon("prices")
        if request.headers.get("hx-request"):
            return page(request, "_prices.html", prices=job_state(conn, "prices"))
        return RedirectResponse("/watchlist", 303)

    # --- budget -------------------------------------------------------------------------------

    def budget_page(request, conn, user, status: int = 200, **more):
        now = int(time.time())
        all_months = budget.months(conn, user["id"], now)
        this = all_months[0][0]
        plan = budget.plan(conn, user["id"], this.left, now) if this.left and this.left.minor > 0 else None
        return page(request, "budget.html", status, user=user, here="budget", this=this, bought=all_months[0][1],
                    earlier=all_months[1:], plan=plan, prices=job_state(conn, "prices"),
                    needs=needs_count(conn, user["id"]), **more)

    @app.get("/budget")
    def budget_view(request: Request, conn: Db, user: User, logged: int = 0):
        just = conn.execute("SELECT * FROM purchases WHERE user_id = ? AND id = ?", (user["id"], logged)).fetchone()
        return budget_page(request, conn, user, just=just)

    @app.post("/budget")
    def budget_amount(request: Request, conn: Db, user: User, amount: Annotated[str, Form()] = ""):
        try:
            wanted = watch.read_price(amount, settings.get(conn, user["id"], "currency"))
        except ValueError:
            return budget_page(request, conn, user, 400, problem=text.t("watch.bad_price"), typed=amount)
        budget.set_amount(conn, user["id"], wanted, int(time.time()))
        return RedirectResponse("/budget", 303)

    @app.post("/budget/bought")
    def budget_bought(request: Request, conn: Db, user: User, paid: Annotated[str, Form()] = "",
                      game_id: Annotated[int, Form()] = 0, title: Annotated[str, Form()] = "",
                      store: Annotated[str, Form()] = "", on: Annotated[str, Form()] = ""):
        now, title, problem, price, when = int(time.time()), title.strip()[:120], "", None, 0
        if game_id:
            title = the_game(conn, user, game_id).game["title"]
        try:
            price = watch.read_price(paid, settings.get(conn, user["id"], "currency"))
        except ValueError:
            pass
        try:
            # Midday, so the date stays the same whatever the clocks do.
            when = now if on in ("", time.strftime("%Y-%m-%d")) else int(time.mktime(time.strptime(on + " 12", "%Y-%m-%d %H")))
        except (ValueError, OverflowError):
            pass
        if not title:
            problem = "buy.need_title"
        elif price is None:
            problem = "watch.bad_price"
        elif not 946684800 < when <= now:
            problem = "buy.bad_day"
        if problem:
            return budget_page(request, conn, user, 400, buy_problem=text.t(problem),
                               typed_buy={"game_id": game_id, "title": title, "paid": paid, "store": store, "on": on})
        with database.transaction(conn):
            logged = budget.log(conn, user["id"], game_id or None, title, store if store in watch.ALL_STORES else "",
                                price, when, now)
        return RedirectResponse(f"/budget?logged={logged}", 303)

    @app.post("/budget/undo")
    def budget_undo(conn: Db, user: User, purchase: Annotated[int, Form()]):
        with database.transaction(conn):
            budget.undo(conn, user["id"], purchase, int(time.time()))
        return RedirectResponse("/budget", 303)

    # --- picks --------------------------------------------------------------------------------

    def read_filters(q) -> picks.Filters:
        """Whatever is in the address, keep only what makes sense."""
        number = lambda key, low, high: (  # noqa: E731
            int(q[key]) if q.get(key, "").isdigit() and low <= int(q[key]) <= high else None)
        return picks.Filters(
            mood=q.get("mood") if q.get("mood") in picks.MOODS else "", genre=q.get("genre") if q.get("genre") in picks.GENRES else "",
            most=number("most", 0, 1000), players=q.get("players") if q.get("players") in ("single", "coop") else "",
            controller=q.get("controller") == "1", linux=q.get("linux") == "1", since=number("since", 1980, 2100))

    @app.get("/for-you")
    def for_you(request: Request, conn: Db, user: User, said: int = 0):
        now, f = int(time.time()), read_filters(request.query_params)
        profile, names = taste.load(conn, user["id"]), dict(conn.execute("SELECT id, name FROM tags").fetchall())
        found = picks.pick(conn, user["id"], now, f)
        prices = job_state(conn, "prices")
        if picks.needs_prices(found, now) and not prices["busy"] and not (prices["last"] and prices["last"]["finished_at"] > now - 600):
            worker.run_soon("prices")
            prices = job_state(conn, "prices")
        just = conn.execute("SELECT f.*, g.title FROM feedback f JOIN games g ON g.id = f.game_id "
                            "WHERE f.user_id = ? AND f.game_id = ?", (user["id"], said)).fetchone()
        kept = [(k, v) for k, v in request.query_params.items() if k in FILTER_KEYS and v]
        return page(request, "foryou.html", user=user, here="foryou", known=profile.known, picks=found, f=f,
                    loves=[names[t] for t in profile.love_tags if t in names],
                    drops=[names[t] for t in profile.drop_tags if t in names],
                    offered=picks.available_filters(conn), genres=[g for g in picks.GENRES if g in names.values()],
                    moods=picks.MOODS, back=urlencode(kept), just=just, prices=prices, catalogue=catalogue.size(conn),
                    gathering=job_state(conn, "catalogue"), answers=conn.execute(
                        "SELECT count(*) FROM feedback WHERE user_id = ?", (user["id"],)).fetchone()[0],
                    this_year=time.localtime(now).tm_year, needs=needs_count(conn, user["id"]))

    @app.post("/for-you/answer")
    def for_you_answer(request: Request, conn: Db, user: User, game_id: Annotated[int, Form()],
                       said: Annotated[str, Form()], reason: Annotated[str, Form()] = "",
                       back: Annotated[str, Form()] = ""):
        now = int(time.time())
        if not conn.execute("SELECT 1 FROM games WHERE id = ?", (game_id,)).fetchone():
            raise HTTPException(404)
        if said == "watch":
            app_id = conn.execute("SELECT external_id FROM external_ids WHERE source = 'steam' AND game_id = ?",
                                  (game_id,)).fetchone()
            info, sorry = look_up(request, user, int(app_id[0])) if app_id else (None, None)
            if sorry or not info:
                return sorry or RedirectResponse("/for-you", 303)
            with database.transaction(conn):
                watch.add(conn, user["id"], info, now)
                conn.execute("DELETE FROM feedback WHERE user_id = ? AND game_id = ? AND answer = 'not_for_me'",
                             (user["id"], game_id))
                taste.compute(conn, user["id"], now)
            worker.run_soon("prices")
            return RedirectResponse(f"/games/{game_id}#watching", 303)
        with database.transaction(conn):
            if said == "undo":
                conn.execute("DELETE FROM feedback WHERE user_id = ? AND game_id = ?", (user["id"], game_id))
            elif said in ("interested", "not_for_me", "played"):
                picks.answer(conn, user["id"], game_id, said,
                             reason if said == "not_for_me" and reason in picks.REASONS else "", now)
            elif said == "loved":  # played somewhere else, and loved it
                picks.answer(conn, user["id"], game_id, "played", "", now)
                conn.execute("INSERT OR IGNORE INTO favourites VALUES (?, ?, ?)", (user["id"], game_id, now))
            else:
                raise HTTPException(404)
            taste.compute(conn, user["id"], now)
        if back == "answers":
            return RedirectResponse("/for-you/answers", 303)
        kept = [(k, v) for k, v in parse_qsl(back) if k in FILTER_KEYS]
        return RedirectResponse("/for-you?" + urlencode(kept + ([] if said == "undo" else [("said", game_id)])), 303)

    @app.get("/for-you/answers")
    def for_you_answers(request: Request, conn: Db, user: User):
        return page(request, "answers.html", user=user, here="foryou", found=conn.execute(
            "SELECT f.*, g.title FROM feedback f JOIN games g ON g.id = f.game_id WHERE f.user_id = ? ORDER BY f.at DESC, f.id DESC",
            (user["id"],)).fetchall(), needs=needs_count(conn, user["id"]))

    @app.post("/taste/never")
    def taste_never(conn: Db, user: User, name: Annotated[str, Form()] = "", undo: Annotated[int, Form()] = 0):
        if undo:
            conn.execute("DELETE FROM blocked_tags WHERE user_id = ? AND tag_id = ?", (user["id"], undo))
            return RedirectResponse("/taste#never", 303)
        row = conn.execute("SELECT id FROM tags WHERE name = ? COLLATE NOCASE", (name.strip(),)).fetchone()
        if not row:
            return RedirectResponse("/taste?never=unknown#never", 303)
        conn.execute("INSERT OR IGNORE INTO blocked_tags VALUES (?, ?, ?)", (user["id"], row["id"], int(time.time())))
        return RedirectResponse("/taste#never", 303)

    @app.post("/taste/adult")
    def taste_adult(conn: Db, user: User, show: Annotated[str, Form()] = ""):
        settings.put(conn, user["id"], "show_adult", "1" if show else "0")
        return RedirectResponse("/taste#never", 303)

    # --- taste --------------------------------------------------------------------------------

    @app.get("/taste")
    def taste_page(request: Request, conn: Db, user: User, find: str = ""):
        profile, names = taste.load(conn, user["id"]), dict(conn.execute("SELECT id, name FROM tags").fetchall())
        mine = conn.execute("SELECT tag_id, opinion FROM taste_corrections WHERE user_id = ? ORDER BY at DESC",
                            (user["id"],)).fetchall()
        decided = {r["tag_id"] for r in mine}
        results, problem = search_games(find)
        blocked = conn.execute("SELECT t.id, t.name FROM blocked_tags b JOIN tags t ON t.id = b.tag_id "
                               "WHERE b.user_id = ? ORDER BY t.name", (user["id"],)).fetchall()
        return page(request, "taste.html", user=user, here="foryou", blocked=blocked,
                    adult=settings.get(conn, user["id"], "show_adult") == "1", known=profile.known,
                    games=[title for title, _, _ in profile.loved],
                    loves=[(t, names[t]) for t in profile.love_tags if t in names and t not in decided],
                    drops=[(t, names[t]) for t in profile.drop_tags if t in names and t not in decided],
                    mine=[(r["tag_id"], names.get(r["tag_id"], "?"), r["opinion"]) for r in mine],
                    tags=sorted((n for t, n in names.items() if t in profile.idf), key=str.lower),
                    favourites=conn.execute(
                        "SELECT g.id, g.title FROM favourites f JOIN games g ON g.id = f.game_id "
                        "WHERE f.user_id = ? ORDER BY f.at", (user["id"],)).fetchall(),
                    enough=taste.MIN_LOVED, find=find, results=results, problem=problem,
                    job=job_state(conn, "taste"), needs=needs_count(conn, user["id"]))

    @app.post("/taste/tag")
    def taste_tag(conn: Db, user: User, opinion: Annotated[str, Form()], tag: Annotated[int, Form()] = 0,
                  name: Annotated[str, Form()] = ""):
        now = int(time.time())
        row = conn.execute("SELECT id FROM tags WHERE id = ? OR name = ? COLLATE NOCASE", (tag, name.strip())).fetchone()
        if not row:
            return RedirectResponse("/taste?unknown=1#correct", 303)
        with database.transaction(conn):
            if opinion in ("1", "0", "-1"):
                conn.execute("INSERT OR REPLACE INTO taste_corrections VALUES (?, ?, ?, ?)",
                             (user["id"], row["id"], int(opinion), now))
            else:
                conn.execute("DELETE FROM taste_corrections WHERE user_id = ? AND tag_id = ?", (user["id"], row["id"]))
            taste.compute(conn, user["id"], now)
        return RedirectResponse("/taste", 303)

    @app.post("/taste/favourite")
    def taste_favourite(request: Request, conn: Db, user: User, app_id: Annotated[int, Form()] = 0,
                        remove: Annotated[int, Form()] = 0):
        info, now = None, int(time.time())
        if not remove:
            info, sorry = look_up(request, user, app_id)
            if sorry:
                return sorry
        with database.transaction(conn):
            if remove:
                conn.execute("DELETE FROM favourites WHERE user_id = ? AND game_id = ?", (user["id"], remove))
            else:
                game_id = games.ensure_game(conn, info.app_id, info.title, now)
                games.save_details(conn, game_id, info, now)
                conn.execute("INSERT OR IGNORE INTO favourites VALUES (?, ?, ?)", (user["id"], game_id, now))
            taste.compute(conn, user["id"], now)
        return RedirectResponse("/taste#favourites", 303)

    # --- alerts -------------------------------------------------------------------------------

    @app.get("/alerts")
    def alerts_page(request: Request, conn: Db, user: User):
        return page(request, "alerts.html", user=user, here="alerts", found=alerts.recent(conn, user["id"]),
                    ready=any(not w.problem() and settings.get(conn, user["id"], f"use_{w.name}") == "1" for w in ways),
                    needs=needs_count(conn, user["id"]))

    @app.post("/alerts/test")
    def alerts_test(request: Request, conn: Db, user: User, channel: Annotated[str, Form()]):
        way = next((w for w in ways if w.name == channel and not w.problem()), None)
        if not way:
            raise HTTPException(404)
        try:
            way.send(Message(text.t("alert.test.title"), text.t("alert.test.body")))
        except NotSent as exc:
            return settings_page(request, conn, user, 502, tested=channel,
                                 test_problem=text.t(f"send.{exc.code}", channel=text.t(f"channel.{channel}")),
                                 test_detail=exc.detail)
        return settings_page(request, conn, user, tested=channel)

    @app.post("/settings/alerts")
    def settings_alerts(request: Request, conn: Db, user: User, address: Annotated[str, Form()] = "",
                        use: Annotated[list[str], Form()] = [],  # noqa: B006 - read only
                        quiet_from: Annotated[int, Form(ge=0, le=23)] = 22, quiet_to: Annotated[int, Form(ge=0, le=23)] = 8,
                        daily_limit: Annotated[int, Form(ge=0, le=50)] = 5,
                        digest_hour: Annotated[int, Form(ge=0, le=23)] = 18):
        address = address.strip().rstrip("/")
        parts = urlsplit(address)
        if address and (parts.scheme not in ("http", "https") or not parts.hostname or parts.query or len(address) > 200):
            return settings_page(request, conn, user, 400, alerts_problem=text.t("settings.bad_address"))
        with database.transaction(conn):
            for key, value in {"address": address, "quiet_from": quiet_from, "quiet_to": quiet_to,
                               "daily_limit": daily_limit, "digest_hour": digest_hour}.items():
                settings.put(conn, user["id"], key, str(value))
            for w in ways:
                if not w.problem():  # one that isn't set up has no box to tick
                    settings.put(conn, user["id"], f"use_{w.name}", "1" if w.name in use else "0")
        worker.run_soon("alerts")
        return settings_page(request, conn, user, alerts_saved=True)

    @app.get("/needs-a-look")
    def needs(request: Request, conn: Db, user: User):
        issues = conn.execute(
            """SELECT m.reason, g.id, g.title, g.cover, e.external_id app_id,
                 EXISTS (SELECT 1 FROM library l WHERE l.game_id = g.id AND l.user_id = m.user_id) owned
               FROM match_issues m JOIN games g ON g.id = m.game_id
               LEFT JOIN external_ids e ON e.game_id = g.id AND e.source = 'steam'
               WHERE m.user_id = ? AND m.resolved_at IS NULL GROUP BY m.id ORDER BY m.id""", (user["id"],)
        ).fetchall()
        return page(request, "needs.html", user=user, here="needs", issues=issues,
                    choices=matching.CHOICES, needs=len(issues))

    @app.post("/needs-a-look")
    def needs_answer(conn: Db, user: User, game_id: Annotated[int, Form()], kind: Annotated[str, Form()]):
        now = int(time.time())
        with database.transaction(conn):
            if kind in matching.CHOICES:
                games.set_kind(conn, user["id"], game_id, kind, now)
            elif kind == "leave":
                games.settle(conn, user["id"], game_id, now)
        return RedirectResponse("/needs-a-look", 303)

    # --- sync ---------------------------------------------------------------------------------

    @app.get("/sync")
    def sync_box(request: Request, conn: Db, user: User, was_busy: Annotated[int, Query()] = 0):
        state = job_state(conn, "sync")
        reply = page(request, "_sync.html", sync=state, steam_id=settings.get(conn, user["id"], "steam_id"))
        if was_busy and not state["busy"]:
            reply.headers["HX-Refresh"] = "true"  # show the freshly imported games
        return reply

    @app.post("/sync")
    def sync_now(request: Request, conn: Db, user: User, accept: Annotated[str, Form()] = "",
                 count: Annotated[int, Form()] = 0):
        if accept in ("library_shrank", "wishlist_shrank"):
            settings.put(conn, user["id"], f"accept_{accept.split('_')[0]}_drop", str(count))
        worker.run_soon("sync")
        if request.headers.get("hx-request"):
            return page(request, "_sync.html", sync=job_state(conn, "sync"),
                        steam_id=settings.get(conn, user["id"], "steam_id"))
        return RedirectResponse("/library", 303)

    # --- settings -----------------------------------------------------------------------------

    def settings_page(request, conn, user, status=200, **more):
        return page(request, "settings.html", status, user=user, here="settings",
                    has_key=bool(config.steam_api_key), needs=needs_count(conn, user["id"]),
                    steam_id=settings.get(conn, user["id"], "steam_id"),
                    steam_name=settings.get(conn, user["id"], "steam_name"), all_stores=watch.ALL_STORES,
                    stores=watch.usual_stores(conn, user["id"]), hours=CHECK_HOURS,
                    ways=[(w.name, w.problem(), settings.get(conn, user["id"], f"use_{w.name}") == "1") for w in ways],
                    clock=time.strftime("%H:%M"), address=settings.get(conn, user["id"], "address"),
                    chosen={k: int(settings.get(conn, user["id"], k))
                            for k in ("check_hours", "target_percent", "min_discount", "quiet_from",
                                      "quiet_to", "daily_limit", "digest_hour")}, **more)

    @app.get("/settings")
    def settings_view(request: Request, conn: Db, user: User):
        return settings_page(request, conn, user)

    @app.post("/settings/steam")
    def settings_steam(request: Request, conn: Db, user: User, profile: Annotated[str, Form()]):
        try:
            found = steam.find_profile(profile[:200])
            visible = found.is_public and steam.owned(found.steam_id) is not None
        except SourceError as exc:
            return settings_page(request, conn, user, 400, typed=profile, steam_problem=explain(exc))
        with database.transaction(conn):
            settings.put(conn, user["id"], "steam_id", found.steam_id)
            settings.put(conn, user["id"], "steam_name", found.name)
        worker.run_soon("sync")
        if visible:
            return settings_page(request, conn, user, steam_good=text.t("steam.good", name=found.name))
        key = "sync.library_hidden" if found.is_public else "sync.private_profile"
        return settings_page(request, conn, user, steam_problem=text.t(key))

    @app.post("/settings/prices")
    def settings_prices(request: Request, conn: Db, user: User, target_percent: Annotated[int, Form()],
                        min_discount: Annotated[int, Form()], check_hours: Annotated[int, Form()],
                        stores: Annotated[list[str], Form()] = []):  # noqa: B006 - read only
        chosen = frozenset(stores) & frozenset(watch.ALL_STORES)
        if not chosen:
            return settings_page(request, conn, user, 400, prices_problem=text.t("settings.need_store"))
        with database.transaction(conn):
            # "Every store" is saved as such, so a store added by an update is included.
            everything = chosen == frozenset(watch.ALL_STORES)
            settings.put(conn, user["id"], "stores", "" if everything else "|".join(sorted(chosen)))
            settings.put(conn, user["id"], "target_percent", str(min(max(target_percent, 5), 95)))
            settings.put(conn, user["id"], "min_discount", str(min(max(min_discount, 0), 95)))
            settings.put(conn, user["id"], "check_hours", str(check_hours if check_hours in CHECK_HOURS else 6))
        worker.reschedule("prices")
        return settings_page(request, conn, user, prices_saved=True)

    @app.post("/settings/look")
    def settings_look(user: User, look: Annotated[str, Form()]):
        reply = RedirectResponse("/settings#look", 303)  # kept per device, so the phone can differ from the PC
        if look in ("light", "dark"):
            reply.set_cookie("look", look, max_age=5 * 365 * 86400, samesite="lax", secure=config.secure_cookie)
        else:
            reply.delete_cookie("look")
        return reply

    @app.post("/settings/password")
    def settings_password(request: Request, conn: Db, user: User, current: Annotated[str, Form()],
                          password: Annotated[str, Form()], again: Annotated[str, Form()]):
        now, address = int(time.time()), request.client.host if request.client else ""
        stored = conn.execute("SELECT password_hash FROM users WHERE id = ?", (user["id"],)).fetchone()[0]
        problem = ""
        if auth.too_many_attempts(conn, address, now):
            problem = "login.too_many"
        elif not auth.check_password(current[:500], stored):
            conn.execute("INSERT INTO login_attempts (address, at) VALUES (?, ?)", (address, now))
            problem = "account.wrong_current"
        elif len(password) < auth.MIN_PASSWORD:
            problem = "account.too_short"
        elif len(password) > 500:
            problem = "account.too_long"
        elif password != again:
            problem = "account.no_match"
        if problem:
            return settings_page(request, conn, user, 400,
                                 password_problem=text.t(problem, n=auth.MIN_PASSWORD))
        auth.set_password(conn, user["id"], password)
        return signed_in(auth.new_session(conn, user["id"], now))

    @app.get("/covers/{game_id}.jpg")
    def cover(game_id: int, conn: Db, user: User):
        row = conn.execute("SELECT cover FROM games WHERE id = ?", (game_id,)).fetchone()
        file = covers.get(row["cover"]) if row and row["cover"] else None
        if not file:
            return PlainTextResponse("", 404)
        return FileResponse(file, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=604800"})

    app.mount("/static", StaticFiles(directory=str(HERE / "static")), name="static")
    return app
