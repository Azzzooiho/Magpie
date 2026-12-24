"""The web app: wiring, security checks and pages."""
import json
import sqlite3
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated
from urllib.parse import urlsplit

import httpx
from fastapi import Depends, FastAPI, Form, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, HTMLResponse, PlainTextResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from magpie import db as database
from magpie.config import PRODUCT_NAME, Config
from magpie.core import games, matching, settings
from magpie.core.sync import SyncReport, run_sync
from magpie.jobs.worker import Job, Worker
from magpie.sources.base import SourceError
from magpie.sources.http import PoliteClient
from magpie.sources.steam_store import SteamStore
from magpie.sources.steam_web import SteamWeb
from magpie.web import auth, text
from magpie.web.covers import Covers

HERE = Path(__file__).parent
CSP = (
    "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; font-src 'self'; "
    "connect-src 'self'; form-action 'self'; base-uri 'none'; frame-ancestors 'none'"
)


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
    covers = Covers(config.cover_dir, transport)

    def sync_job(conn: sqlite3.Connection, now: int) -> SyncReport:
        report = SyncReport("stopped", "sync.no_profile")
        for user in conn.execute("SELECT id FROM users").fetchall():
            report = run_sync(conn, user["id"], steam, store, now)
        return report

    def tidy_job(conn: sqlite3.Connection, now: int) -> SyncReport:
        conn.execute("DELETE FROM sessions WHERE expires_at < ?", (now,))
        conn.execute("DELETE FROM login_attempts WHERE at < ?", (now - 86400,))
        conn.execute("DELETE FROM http_cache WHERE expires_at < ?", (now,))
        conn.execute("DELETE FROM job_runs WHERE started_at < ?", (now - 90 * 86400,))
        covers.trim()
        return SyncReport("ok", "tidy.done")

    worker = Worker(open_db, [Job("sync", 86400, sync_job), Job("tidy", 86400, tidy_job, 3600)])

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
        t=text.t, ago=text.ago, playtime=text.playtime, day=text.day, app_name=PRODUCT_NAME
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
        return templates.TemplateResponse(request, template, context, status_code=status)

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

    def sync_state(conn) -> dict:
        job = conn.execute("SELECT * FROM jobs WHERE name = 'sync'").fetchone()
        last = conn.execute(
            "SELECT * FROM job_runs WHERE job = 'sync' AND outcome != 'running' ORDER BY id DESC LIMIT 1"
        ).fetchone()
        good = conn.execute(
            "SELECT max(finished_at) FROM job_runs WHERE job = 'sync' AND outcome = 'ok'"
        ).fetchone()[0]
        busy = bool(job and (job["running_since"] or job["next_run"] <= time.time()))
        state = {"busy": busy, "last": last, "good": good, "message": "", "shrank": "", "now": 0}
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
        played = conn.execute(
            """SELECT g.id, g.title, g.cover, max(l.minutes_total) minutes_total,
                 max(l.minutes_recent) minutes_recent FROM library l JOIN games g ON g.id = l.game_id
               WHERE l.user_id = ? AND l.missing_since IS NULL AND l.minutes_recent > 0
               GROUP BY g.id ORDER BY max(l.minutes_recent) DESC LIMIT 4""", (user["id"],)
        ).fetchall()
        count = conn.execute(
            """SELECT (SELECT count(DISTINCT game_id) FROM library WHERE user_id = :u
                         AND missing_since IS NULL) owned,
                      (SELECT count(DISTINCT game_id) FROM watchlist WHERE user_id = :u
                         AND state = 'watching') wished""", {"u": user["id"]}
        ).fetchone()
        return page(request, "home.html", user=user, here="home", played=played, count=count,
                    steam_id=settings.get(conn, user["id"], "steam_id"), sync=sync_state(conn),
                    needs=needs_count(conn, user["id"]))

    @app.get("/library")
    def library(request: Request, conn: Db, user: User, find: str = ""):
        owned = conn.execute(
            """SELECT g.id, g.title, g.kind, g.edition, g.cover, max(l.minutes_total) minutes_total,
                 max(l.last_played) last_played, max(l.source = 'manual') by_hand,
                 min(l.missing_since) missing_since
               FROM library l JOIN games g ON g.id = l.game_id WHERE l.user_id = ?
               GROUP BY g.id ORDER BY max(l.minutes_total) DESC, g.title COLLATE NOCASE""", (user["id"],)
        ).fetchall()
        wished = conn.execute(
            """SELECT g.id, g.title, g.kind, g.edition, g.cover, g.release_state, g.release_date
               FROM watchlist w JOIN games g ON g.id = w.game_id
               WHERE w.user_id = ? AND w.state = 'watching'
               GROUP BY g.id ORDER BY min(w.steam_priority), g.title COLLATE NOCASE""", (user["id"],)
        ).fetchall()
        results, problem = None, ""
        if find.strip():
            try:
                order = store.search(find.strip()[:80])[:12]
                found = store.details(order)
                results = [found[a] for a in order if a in found]
            except SourceError as exc:
                problem = explain(exc)
        return page(request, "library.html", user=user, here="library", owned=owned, wished=wished,
                    find=find, results=results, problem=problem, sync=sync_state(conn),
                    needs=needs_count(conn, user["id"]))

    @app.post("/library/add")
    def library_add(request: Request, conn: Db, user: User, app_id: Annotated[int, Form()]):
        try:
            info = store.details([app_id]).get(app_id)
        except SourceError as exc:
            return page(request, "message.html", 502, user=user, title=text.t("error.title"),
                        body=explain(exc))
        if not info:
            return page(request, "message.html", 404, user=user, title=text.t("error.404.title"),
                        body=text.t("library.no_such_game"))
        with database.transaction(conn):
            games.add_owned_by_hand(conn, user["id"], info, int(time.time()))
        return RedirectResponse("/library", 303)

    @app.post("/library/remove")
    def library_remove(conn: Db, user: User, game_id: Annotated[int, Form()]):
        with database.transaction(conn):
            games.remove_owned_by_hand(conn, user["id"], game_id, int(time.time()))
        return RedirectResponse("/library", 303)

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
        state = sync_state(conn)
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
            return page(request, "_sync.html", sync=sync_state(conn),
                        steam_id=settings.get(conn, user["id"], "steam_id"))
        return RedirectResponse("/", 303)

    # --- settings -----------------------------------------------------------------------------

    def settings_page(request, conn, user, status=200, **more):
        return page(request, "settings.html", status, user=user, here="settings",
                    has_key=bool(config.steam_api_key), needs=needs_count(conn, user["id"]),
                    steam_id=settings.get(conn, user["id"], "steam_id"),
                    steam_name=settings.get(conn, user["id"], "steam_name"), **more)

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
