import logging
import threading
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import urlencode

import psycopg
from fastapi import FastAPI, Form, Request
from fastapi.responses import PlainTextResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from . import access, database
from .starting_data import StartingDataError

log = logging.getLogger("uvicorn.error")
HERE = Path(__file__).parent
templates = Jinja2Templates(directory=HERE / "templates")
templates.env.filters["money"] = lambda v: f"${v:,.2f}"
templates.env.filters["qty"] = lambda v: f"{v:,.2f}".rstrip("0").rstrip(".")
templates.env.filters["percent"] = lambda v: f"{v * 100:.2f}".rstrip("0").rstrip(".") + "%"
templates.env.filters["day"] = lambda v: f"{v.day} {v:%b %Y}"

_ready = False
_ready_lock = threading.Lock()


def ensure_ready():
    """Prepare the database once. If it fails, the next page view tries again."""
    global _ready
    with _ready_lock:
        if not _ready:
            database.prepare()
            _ready = True


@asynccontextmanager
async def lifespan(_app):
    try:
        ensure_ready()
    except Exception as e:  # the page explains the problem; the app stays up so it can recover
        log.error("Database not ready: %s", type(e).__name__)
    yield


app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
app.mount("/static", StaticFiles(directory=HERE / "static"), name="static")


def error_page(request, title, details, status):
    return templates.TemplateResponse(request, "message.html", {"title": title, "details": details}, status_code=status)


@app.middleware("http")
async def require_access(request: Request, call_next):
    path = request.url.path
    if path == "/healthz" or path.startswith("/static/"):
        return await call_next(request)

    code = access.access_code()
    if code is None:
        response = error_page(request, "Setup isn't finished", [
            "The access code (ACCESS_CODE) is missing or unsuitable. It needs at least 12 characters, "
            "using only letters, digits, hyphens and underscores."], 503)
    elif request.method == "GET" and "code" in request.query_params:
        rest = [(k, v) for k, v in request.query_params.multi_items() if k != "code"]
        if access.same(request.query_params["code"], code):
            # A single leading slash keeps the redirect on this site
            target = "/" + path.lstrip("/\\") + ("?" + urlencode(rest) if rest else "")
            response = RedirectResponse(target, status_code=303)
            https = request.headers.get("x-forwarded-proto", request.url.scheme) == "https"
            response.set_cookie(access.COOKIE, access.pass_for(code), max_age=60 * 60 * 24 * 30, httponly=True,
                                secure=https, samesite="lax")
        else:
            response = error_page(request, "That link doesn't work", [
                "The access code in the link is wrong or has changed. Please ask for the current link."], 403)
    elif access.same(request.cookies.get(access.COOKIE), access.pass_for(code)):
        response = await call_next(request)
    else:
        response = error_page(request, "You need the access link", [
            "Please open the app using the full link you were sent."], 403)
    response.headers["Cache-Control"] = "no-store"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["X-Robots-Tag"] = "noindex"
    response.headers["X-Frame-Options"] = "DENY"
    return response


@app.exception_handler(database.SetupError)
def setup_error(request, e):
    return error_page(request, "Setup isn't finished", [str(e)], 503)


@app.exception_handler(StartingDataError)
def starting_data_error(request, e):
    return error_page(request, "The starting data has a problem, so nothing was loaded", e.problems, 500)


@app.exception_handler(psycopg.Error)
def database_error(request, e):
    log.error("Database error: %s", type(e).__name__)
    return error_page(request, "The database isn't responding correctly", [
        "Nothing was changed by this request. Please try again in a minute.",
        "If it keeps happening, check the database address (DATABASE_URL) in the hosting settings."], 503)


@app.exception_handler(Exception)
def unexpected_error(request, e):
    return error_page(request, "Something went wrong", ["The request did not finish. Please try again."], 500)


@app.get("/healthz")
def healthz():
    return PlainTextResponse("ok")


@app.get("/")
def home(request: Request, reset: str = ""):
    ensure_ready()
    return templates.TemplateResponse(request, "home.html", {**database.overview(), "just_reset": reset == "done"})


@app.post("/reset")
def reset_demo(request: Request, confirm: str = Form("")):
    if confirm != "yes":
        return error_page(request, "Nothing was reset", ["The reset was not confirmed."], 400)
    ensure_ready()
    database.reset()
    return RedirectResponse("/?reset=done", status_code=303)
