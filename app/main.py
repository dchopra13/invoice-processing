import asyncio
import hashlib
import json
import logging
import threading
from contextlib import asynccontextmanager
from decimal import Decimal
from pathlib import Path
from urllib.parse import quote, urlencode

import psycopg
from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.exceptions import RequestValidationError
from fastapi.responses import PlainTextResponse, RedirectResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.exceptions import HTTPException as AnyHTTPError

from . import access, checks, database, decisions, messages, pdf, runs
from .starting_data import StartingDataError, our_company

log = logging.getLogger("uvicorn.error")
HERE = Path(__file__).parent
templates = Jinja2Templates(directory=HERE / "templates")
templates.env.filters.update(money=checks.money, qty=checks.qty, percent=checks.percent, day=checks.day)
templates.env.filters["num"] = lambda v: checks.qty(Decimal(str(v)))
templates.env.filters["amount"] = lambda v, sign=False: ("+" if sign and float(v) > 0 else "−" if float(v) < 0 else "") + checks.money(abs(Decimal(v)))
templates.env.globals["STATES"] = runs.STATES
# Changes whenever the script or styles change, so browsers never keep an old copy after an update
templates.env.globals["ASSETS"] = hashlib.sha256(b"".join((HERE / "static" / f).read_bytes() for f in ("app.js", "style.css"))).hexdigest()[:10]
SAMPLES_DIR = HERE.parent / "samples"
SAMPLES = json.loads((SAMPLES_DIR / "samples.json").read_text(encoding="utf-8"))
EDGE_CASES = json.loads((SAMPLES_DIR / "edge_cases.json").read_text(encoding="utf-8"))
SAMPLE_FILES = {s["file"]: SAMPLES_DIR / "invoices" / s["file"] for s in SAMPLES} | {s["file"]: SAMPLES_DIR / "edge_cases" / s["file"] for s in EDGE_CASES["samples"]}

_ready = False
_ready_lock = threading.Lock()


def ensure_ready():
    """Prepare the database once. If it fails, the next page view tries again."""
    global _ready
    with _ready_lock:
        if not _ready:
            database.prepare()
            runs.close_stuck()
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
        "Please try again in a minute. If you were approving, rejecting or uploading, check Invoice history first to see whether it was saved.",
        "If it keeps happening, check the database address (DATABASE_URL) in the hosting settings."], 503)


@app.exception_handler(Exception)
def unexpected_error(request, e):
    return error_page(request, "Something went wrong", ["The request did not finish. Please try again."], 500)


@app.get("/healthz")
def healthz():
    return PlainTextResponse("ok")


@app.exception_handler(AnyHTTPError)
def http_error(request, e):
    if e.status_code == 404:
        return not_found(request, e)
    return error_page(request, "That didn't go through", ["Nothing was changed. Please go back to the dashboard and try again."], e.status_code)


@app.exception_handler(RequestValidationError)
def not_found(request, e):
    return error_page(request, "We can't find that page", ["The invoice may have been cleared by a demo reset."], 404)


def page(request, template, http_status=200, **values):
    return templates.TemplateResponse(request, template, values, status_code=http_status)


def get_run(run_id):
    ensure_ready()
    runs.close_stuck()
    run = runs.get(run_id)
    if not run:
        raise HTTPException(404)
    return run


@app.get("/")
def dashboard(request: Request, reset: str = ""):
    ensure_ready()
    runs.close_stuck()
    held = sorted(runs.recent(states=["needs_review"]), key=lambda r: min((checks.SERIOUSNESS.index(c) for c in r["problem_codes"]), default=99))
    return page(request, "dashboard.html", nav="dashboard", counts=runs.counts(), ready=runs.recent(states=["ready"]), held=held,
                repeats=sum("duplicate" in r["problem_codes"] for r in held),
                recent=runs.recent(limit=8), just_reset=reset == "done")


@app.get("/process")
def process(request: Request):
    return process_page(request)


def process_page(request, http_status=200, problem=""):
    ensure_ready()
    return page(request, "process.html", http_status, nav="process", start_here=SAMPLES, levels=EDGE_CASES["levels"], samples=EDGE_CASES["samples"],
                approved=runs.approved_numbers(), problem=problem)


@app.post("/process")
def start(request: Request, file: UploadFile | None = File(None), sample: str = Form("")):
    ensure_ready()
    try:
        if sample in SAMPLE_FILES:
            name, data = sample, SAMPLE_FILES[sample].read_bytes()
        elif file and file.filename:
            name, data = file.filename[-120:], file.file.read(pdf.MAX_BYTES + 1)
        else:
            raise pdf.UploadProblem("Please choose an invoice PDF or one of the samples.")
        run_id = runs.create(name, data)
    except pdf.UploadProblem as e:
        return process_page(request, 400, str(e))
    return RedirectResponse(f"/runs/{run_id}", status_code=303)


@app.get("/runs/{run_id}")
def run_page(request: Request, run_id: int):
    run = get_run(run_id)
    return page(request, "run.html", nav="process" if run["state"] == "running" else "history", run=run)


@app.get("/runs/{run_id}/events")
async def run_events(request: Request, run_id: int):
    """Sends each step to the browser the moment it changes."""
    def changed(sent):
        run = runs.get(run_id)
        if not run:
            return {}, True
        steps = {s["key"]: templates.get_template("_step.html").render(step=s) for s in run["steps"]}
        return {k: html for k, html in steps.items() if sent.get(k) != html}, run["state"] != "running"

    async def stream():
        entry, sent = runs.listen(run_id), {}
        try:
            while True:
                new, finished = await run_in_threadpool(changed, sent)
                sent.update(new)
                yield f"data: {json.dumps({'steps': new, 'finished': finished})}\n\n"
                if finished:
                    return
                try:  # a slow look every few seconds covers anything missed
                    await asyncio.wait_for(entry[1].get(), timeout=4)
                except asyncio.TimeoutError:
                    pass
        finally:
            runs.stop_listening(run_id, entry)
    return StreamingResponse(stream(), media_type="text/event-stream", headers={"X-Accel-Buffering": "no"})


@app.get("/runs/{run_id}/retry")
def retry_opened_as_page(run_id: int):
    return RedirectResponse(f"/runs/{run_id}", status_code=303)


@app.post("/runs/{run_id}/retry")
def retry(run_id: int):
    ensure_ready()
    runs.retry(run_id)
    return RedirectResponse(f"/runs/{run_id}", status_code=303)


def decision_page(request, run, status=200, problem="", form=None):
    changes = run["changes"] or decisions.preview(run)
    vendor, order = database.vendor(run["vendor_id"]), database.purchase_order(run["po_number"])
    company = our_company()
    for item in run["problems"]:
        item["message"] = messages.draft(item, run, vendor, order, company)
    return page(request, "decision.html", status, nav="history", run=run, changes=changes, problem=problem, form=form or {},
                vendor=vendor, order=order)


@app.get("/runs/{run_id}/decision")
def decision(request: Request, run_id: int):
    run = get_run(run_id)
    if run["state"] in ("running", "error"):
        return RedirectResponse(f"/runs/{run_id}", status_code=303)
    return decision_page(request, run)


@app.post("/runs/{run_id}/decision")
def decide(request: Request, run_id: int, decision: str = Form(""), name: str = Form(""), reason: str = Form(""), number_confirmed: str = Form("")):
    ensure_ready()
    try:
        decisions.decide(run_id, decision, name, reason, number_confirmed == "yes")
    except decisions.Refused as e:
        run = get_run(run_id)
        if run["state"] in ("running", "error"):
            return error_page(request, "Your decision wasn't recorded", [str(e)], 409)
        return decision_page(request, run, 409, str(e), {"name": name, "reason": reason, "number_confirmed": number_confirmed})
    if decision == "approved":
        try:
            decisions.confirm_saved(run_id)
        except psycopg.Error as e:  # the approval is saved; the page will say the balance isn't confirmed
            log.error("Balance not confirmed: %s", type(e).__name__)
    return RedirectResponse(f"/runs/{run_id}/decision", status_code=303)


@app.get("/runs/{run_id}/resolve")
def resolve_opened_as_page(run_id: int):
    return RedirectResponse(f"/runs/{run_id}/decision", status_code=303)


@app.post("/runs/{run_id}/resolve")
async def resolve(request: Request, run_id: int):
    form = {k: v for k, v in (await request.form()).items() if isinstance(v, str)}
    details = {k: v.strip()[:200] for k, v in form.items() if k not in ("key", "action", "name", "reason")}

    def work():
        ensure_ready()
        try:
            decisions.resolve(run_id, form.get("key", ""), form.get("action", ""), form.get("name", ""), form.get("reason", ""), details)
        except decisions.Refused as e:
            run = get_run(run_id)
            if run["state"] in ("running", "error"):
                return error_page(request, "That wasn't recorded", [str(e)], 409)
            return decision_page(request, run, 409, str(e), form)
        return RedirectResponse(f"/runs/{run_id}/decision", status_code=303)
    return await run_in_threadpool(work)


def file_response(content, media_type, headers=None):
    if not content:
        raise HTTPException(404)
    return Response(bytes(content), media_type=media_type, headers={"X-Content-Type-Options": "nosniff", **(headers or {})})


@app.get("/runs/{run_id}/pages/{number}.jpg")
def page_image(run_id: int, number: int):
    return file_response(runs.page_image(run_id, number), "image/jpeg")


@app.get("/runs/{run_id}/invoice.pdf")
def invoice_pdf(run_id: int):
    return file_response(runs.pdf_file(run_id), "application/pdf", {"Content-Disposition": "inline; filename*=UTF-8''" + quote(f"invoice-{run_id}.pdf")})


@app.get("/runs/{run_id}/number.jpg")
def number_close_up(run_id: int):
    number = get_run(run_id)["fields"].get("invoice_number")
    if not number or not number["box"]:
        raise HTTPException(404)
    return file_response(pdf.close_up(runs.pdf_file(run_id), number["page"], number["box"]), "image/jpeg")


@app.get("/runs/{run_id}/close-up/{field}.jpg")
def close_up(run_id: int, field: str):
    value = get_run(run_id)["fields"].get(field) if field in ("bank_routing_number", "bank_account_number") else None
    if not value or not value["box"]:
        raise HTTPException(404)
    return file_response(pdf.close_up(runs.pdf_file(run_id), value["page"], value["box"]), "image/jpeg")


@app.get("/history")
def history(request: Request, status: str = ""):
    ensure_ready()
    runs.close_stuck()
    status = status if status in runs.STATES else ""
    return page(request, "history.html", nav="history", runs=runs.recent(states=[status] if status else None), status=status, counts=runs.counts())


@app.get("/orders")
def orders(request: Request):
    ensure_ready()
    return page(request, "orders.html", nav="orders", orders=database.purchase_orders())


@app.get("/vendors")
def vendors(request: Request):
    ensure_ready()
    return page(request, "vendors.html", nav="vendors", vendors=database.vendors())


@app.get("/vendors/{vendor_id}")
def vendor_page(request: Request, vendor_id: str):
    ensure_ready()
    vendor = next((v for v in database.vendors() if v["vendor_id"] == vendor_id), None)
    if not vendor:
        raise HTTPException(404)
    return page(request, "vendor.html", nav="vendors", vendor=vendor, orders=[o for o in database.purchase_orders() if o["vendor_id"] == vendor_id],
                invoices=runs.recent(vendor_id=vendor_id))


@app.get("/reset")
def reset_opened_as_page(request: Request):
    """Reached if a sleeping server lost the button press, or the page was refreshed. Never resets by itself."""
    ensure_ready()
    return page(request, "reset.html", loaded=database.last_loaded())


@app.post("/reset")
def reset_demo(request: Request, confirm: str = Form("")):
    if confirm != "yes":
        return error_page(request, "Nothing was reset", ["The reset was not confirmed."], 400)
    ensure_ready()
    database.reset()
    return RedirectResponse("/?reset=done", status_code=303)
