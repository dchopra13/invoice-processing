"""Processes an invoice in the background, saving and announcing each step as it really happens."""
import asyncio
import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from psycopg.types.json import Jsonb

from . import checks, database, gemini, pdf, reading
from .starting_data import our_company

log = logging.getLogger("uvicorn.error")
workers = ThreadPoolExecutor(max_workers=3, thread_name_prefix="run")
STUCK_AFTER = "4 minutes"  # longer than the slowest possible Gemini wait
STATES = {"running": "Checking", "ready": "Ready to approve", "needs_review": "Needs review", "approved": "Approved",
          "rejected": "Rejected", "error": "Error"}


class Stopped(Exception):
    """This run was reset, retried or already finished, so this worker must leave it alone."""


# --- Live updates -----------------------------------------------------------

_listeners, _listeners_lock = {}, threading.Lock()


def listen(run_id):
    entry = (asyncio.get_running_loop(), asyncio.Queue())
    with _listeners_lock:
        _listeners.setdefault(run_id, []).append(entry)
    return entry


def stop_listening(run_id, entry):
    with _listeners_lock:
        _listeners[run_id].remove(entry)
        if not _listeners[run_id]:
            del _listeners[run_id]


def _announce(run_id, step=None):
    with _listeners_lock:
        for loop, queue in _listeners.get(run_id, []):
            try:
                loop.call_soon_threadsafe(queue.put_nowait, step)
            except RuntimeError:
                pass  # that browser's connection has already gone


# --- Starting and retrying --------------------------------------------------

def create(file_name, data):
    """Save the PDF and start checking it. Raises pdf.UploadProblem if the file can't be used."""
    pages, is_scan = pdf.open_invoice(data)
    with database.connect() as conn:
        run_id = conn.execute("INSERT INTO runs (file_name, pdf, is_scan) VALUES (%s, %s, %s) RETURNING id",
                              [file_name, data, is_scan]).fetchone()["id"]
        for number, page in enumerate(pages, 1):
            conn.execute("INSERT INTO run_pages (run_id, page, width, height, image) VALUES (%s, %s, %s, %s, %s)",
                         [run_id, number, page["width"], page["height"], page["image"]])
        for position, (key, _) in enumerate(checks.STEPS, 1):
            conn.execute("INSERT INTO run_steps (run_id, position, key) VALUES (%s, %s, %s)", [run_id, position, key])
        _event(conn, run_id, f"Uploaded {file_name}")
    workers.submit(_process, run_id, 1)
    return run_id


def retry(run_id):
    """Check again after an error or a review. A reading that already passed is kept, saving a Gemini request."""
    with database.connect() as conn:
        run = conn.execute("""UPDATE runs SET state = 'running', attempt = attempt + 1, summary = '', matches = NULL, updated_at = now()
                              WHERE id = %s AND state IN ('error', 'needs_review') RETURNING attempt""", [run_id]).fetchone()
        if not run:
            return False
        read = conn.execute("SELECT status FROM run_steps WHERE run_id = %s AND key = 'read'", [run_id]).fetchone()
        keep = "read" if read["status"] in (checks.PASSED, checks.ACCEPTED) else ""
        if not keep:
            conn.execute("""UPDATE runs SET reading = NULL, vendor_id = NULL, vendor_name = NULL, invoice_number = NULL,
                            number_key = NULL, total = NULL, po_number = NULL, wording = NULL WHERE id = %s""", [run_id])
        conn.execute("UPDATE run_steps SET status = 'waiting', result = NULL, duration_ms = NULL WHERE run_id = %s AND key <> %s", [run_id, keep])
        _event(conn, run_id, "Checked again" + (", keeping the earlier reading" if keep else ""))
    workers.submit(_process, run_id, run["attempt"])
    return True


def recheck(run_id):
    """Run the checks again straight away after a reviewer resolves something. The reading is always kept."""
    with database.connect() as conn:
        run = conn.execute("""UPDATE runs SET state = 'running', attempt = attempt + 1, summary = '', matches = NULL, updated_at = now()
                              WHERE id = %s AND state IN ('needs_review', 'ready') RETURNING attempt""", [run_id]).fetchone()
        if not run:
            return
        conn.execute("UPDATE run_steps SET status = 'waiting', result = NULL, duration_ms = NULL WHERE run_id = %s AND key <> 'read'", [run_id])
    _process(run_id, run["attempt"])


def close_stuck():
    """A restart can interrupt a run. Show that as an error instead of leaving it running forever."""
    with database.connect() as conn:
        for run in conn.execute(f"""UPDATE runs SET state = 'error', updated_at = now(), summary = 'The app restarted while checking this invoice. Please retry.'
                WHERE state = 'running' AND updated_at < now() - interval '{STUCK_AFTER}' RETURNING id""").fetchall():
            conn.execute("UPDATE run_steps SET status = CASE status WHEN 'running' THEN 'error' ELSE 'not_run' END WHERE run_id = %s AND status IN ('running', 'waiting')", [run["id"]])
            _event(conn, run["id"], "Stopped by an app restart")


def _event(conn, run_id, text):
    conn.execute("INSERT INTO run_events (run_id, text) VALUES (%s, %s)", [run_id, text])


# --- The process ------------------------------------------------------------

def _process(run_id, attempt):
    try:
        with database.connect(autocommit=True) as conn:
            _Worker(conn, run_id, attempt).work()
    except Stopped:
        pass
    except Exception as e:
        log.error("Run %s failed: %s", run_id, type(e).__name__, exc_info=not isinstance(e, gemini.AIProblem))
        message = str(e) if isinstance(e, gemini.AIProblem) else "Something went wrong while checking this invoice. Nothing was approved."
        try:
            _fail(run_id, attempt, message)
        except Exception as again:  # the database itself is unavailable; close_stuck will tidy up later
            log.error("Run %s could not be marked as failed: %s", run_id, type(again).__name__)
    _announce(run_id, "end")


def _fail(run_id, attempt, message):
    with database.connect() as conn:
        if conn.execute("UPDATE runs SET state = 'error', summary = %s, updated_at = now() WHERE id = %s AND attempt = %s AND state = 'running'",
                        [message, run_id, attempt]).rowcount:
            conn.execute("UPDATE run_steps SET status = CASE status WHEN 'running' THEN 'error' ELSE 'not_run' END WHERE run_id = %s AND status IN ('running', 'waiting')", [run_id])
            _event(conn, run_id, f"Stopped with an error. {message}")


class _Worker:
    def __init__(self, conn, run_id, attempt):
        self.conn, self.run_id, self.attempt, self.results, self.resolutions = conn, run_id, attempt, {}, {}

    def save(self, **values):
        """Update the run, but only while this attempt is still the current one."""
        names = ", ".join(f"{name} = %({name})s" for name in values)  # names come from this file only
        done = self.conn.execute(f"UPDATE runs SET {names}, updated_at = now() WHERE id = %(id)s AND attempt = %(attempt)s AND state = 'running'",
                                 {**values, "id": self.run_id, "attempt": self.attempt})
        if not done.rowcount:
            raise Stopped

    def step(self, key, check):
        """Run one check and record its real duration. check returns (Result, anything else)."""
        self.save(summary="")
        self.conn.execute("UPDATE run_steps SET status = 'running' WHERE run_id = %s AND key = %s", [self.run_id, key])
        _announce(self.run_id, key)
        started = time.perf_counter()
        result, extra = check()
        result = checks.settle(result, self.resolutions)
        took = (time.perf_counter() - started) * 1000
        self.save(summary="")
        self.results[key] = result.as_dict()
        self.conn.execute("UPDATE run_steps SET status = %s, result = %s, duration_ms = %s WHERE run_id = %s AND key = %s",
                          [result.status, Jsonb(self.results[key]), took, self.run_id, key])
        _announce(self.run_id, key)
        return extra

    def work(self):
        conn, run_id = self.conn, self.run_id
        run = conn.execute("SELECT * FROM runs WHERE id = %s", [run_id]).fetchone()
        if not run:
            raise Stopped
        for found in conn.execute("SELECT * FROM resolutions WHERE run_id = %s AND resolves ORDER BY id", [run_id]).fetchall():
            self.resolutions[found["problem_key"]] = {k: found[k] for k in ("action", "name", "reason", "details")} | {"at": found["at"].isoformat()}
        self.wording = checks.Wording(run["wording"])
        if run["reading"]:
            inv = checks.Invoice(run["reading"])
            self.results["read"] = conn.execute("SELECT result FROM run_steps WHERE run_id = %s AND key = 'read'", [run_id]).fetchone()["result"]
        else:
            inv = self.step("read", lambda: self.read(run))

        if checks.other_document(inv):
            self.stop_here(inv)
            return
        self.step("company", lambda: (checks.check_company(inv, our_company()), None))
        vendor = self.step("vendor", lambda: checks.check_vendor(inv, conn.execute("SELECT * FROM vendors").fetchall()))
        self.save(vendor_id=vendor and vendor["vendor_id"], vendor_name=vendor["name"] if vendor else inv.get("vendor_name"))
        self.step("bank", lambda: (checks.check_bank(inv, vendor, run["is_scan"]), None))
        net = self.step("totals", lambda: checks.check_totals(inv))
        order = self.step("po", lambda: self.find_po(inv, vendor))
        self.save(po_number=order and order["po_number"], po_inferred=bool(order and not inv.get("po_number")), wording=Jsonb(self.wording.entries))
        history = approved_history(conn, order["po_number"]) if order else []
        bill = self.step("match", lambda: checks.check_match(inv, order, net, wording=self.wording, history=history))
        self.save(wording=Jsonb(self.wording.entries))
        items = checks.items_of(inv, order, bill)
        self.save(items=Jsonb(items))
        self.step("repeat", lambda: (checks.check_repeat(inv, vendor, other_invoices(conn, run_id, vendor and vendor["vendor_id"]), items), None))
        self.finish(bill, net)

    def stop_here(self, inv):
        """Not an invoice, so nothing else is worth checking."""
        for key, _ in checks.STEPS:
            if key not in ("read", "recommend"):
                self.step(key, lambda: (checks.Result(checks.NOT_RUN, "Not checked", "Not checked, because this isn't an invoice."), None))
        self.finish(None, None)

    def finish(self, bill, net):
        """Recommend, then save the outcome. Only a run with nothing left to resolve can become ready."""
        conn, run_id = self.conn, self.run_id
        self.step("recommend", lambda: (checks.recommend(self.results), None))
        verdict = self.results["recommend"]
        ready = verdict["status"] in (checks.PASSED, checks.ACCEPTED) and bill is not None
        problems = checks.all_problems(self.results)
        _event(conn, run_id, "Recommended for approval" if ready and not problems else verdict["finding"] if ready else f"Needs review. {verdict['reason']}")
        self.save(matches=Jsonb(bill["lines"]) if ready else None, charges=Jsonb(bill["charges"]) if ready and bill["charges"] else None, summary=verdict["finding"] if ready else verdict["reason"], state="ready" if ready else "needs_review",
                  net=net, problems=[p["code"] for p in problems], exceptions=len(problems) if ready else 0)

    def read(self, run):
        images = [p["image"] for p in self.conn.execute("SELECT image FROM run_pages WHERE run_id = %s ORDER BY page", [self.run_id]).fetchall()]
        found = reading.read(run["pdf"], images, run["is_scan"])
        inv = checks.Invoice(found)
        number = inv.get("invoice_number")
        self.save(reading=Jsonb(found), vendor_name=inv.get("vendor_name"), invoice_number=number,
                  number_key=checks.code(number) if number else None, total=inv.get("total"), model=gemini.model_used())
        _event(self.conn, self.run_id, f"Read by {gemini.model_used()}")
        result = checks.check_reading(inv, len(images), run["is_scan"])
        result.note = f"Read by {gemini.model_used()}"
        return result, inv

    def find_po(self, inv, vendor):
        wanted = checks.code(inv.get("po_number"))
        orders = self.conn.execute("SELECT p.*, v.name AS vendor_name FROM purchase_orders p JOIN vendors v USING (vendor_id) ORDER BY po_number").fetchall()
        printed = inv.fields["po_number"]["printed"] or inv.fields["po_number"]["note"]
        if not printed and vendor:  # nothing printed at all; an unclear or wrong number is never replaced by a guess
            mine = [o for o in orders if o["vendor_id"] == vendor["vendor_id"] and o["status"] == "open"]
            for o in mine:
                o["lines"] = self.conn.execute("SELECT * FROM po_lines WHERE po_number = %s ORDER BY line_number", [o["po_number"]]).fetchall()
            chosen = self.resolutions.get(checks.NO_PO, {}).get("details", {}).get("po")
            return checks.infer_po(inv, vendor, mine, chosen, self.wording.wrap(gemini.match_wording))
        order = next((o for o in orders if wanted and checks.code(o["po_number"]) == wanted), None)
        if order:
            order["lines"] = self.conn.execute("SELECT * FROM po_lines WHERE po_number = %s ORDER BY line_number", [order["po_number"]]).fetchall()
        result = checks.check_po(inv, vendor, order)
        return result, order if result.status == checks.PASSED else None


def approved_history(conn, po_number):
    """What approved invoices have already billed on a PO, and any price increases accepted with them."""
    return conn.execute("""SELECT c.line_number, c.left_before - c.left_after AS quantity, c.price_increase AS increase, r.id AS run,
                                  r.invoice_number AS number, to_char(d.decided_at, 'FMDD Mon YYYY') AS date
        FROM balance_changes c JOIN runs r ON r.id = c.run_id JOIN decisions d ON d.run_id = r.id
        WHERE c.po_number = %s AND r.state = 'approved' AND c.left_before <> c.left_after ORDER BY d.decided_at""", [po_number]).fetchall()


def other_invoices(conn, run_id, vendor_id, approved_only=False):
    """This vendor's invoices to compare with: every approved one, and earlier ones still waiting for a decision."""
    rows = conn.execute("""SELECT id, created_at, state, reading, items FROM runs WHERE vendor_id = %s AND id <> %s AND reading IS NOT NULL
            AND (state = 'approved' OR (NOT %s AND id < %s AND state IN ('ready', 'needs_review'))) ORDER BY id""", [vendor_id, run_id, approved_only, run_id]).fetchall()
    for found in rows:
        found["inv"] = checks.Invoice(found.pop("reading"))
        found["items"] = found["items"] or checks.items_of(found["inv"], None, None)
    return rows


# --- Reading runs back ------------------------------------------------------

SUMMARY_COLUMNS = """r.id, r.created_at, r.state, r.file_name, r.is_scan, r.vendor_id, r.vendor_name, r.invoice_number, r.total,
                     r.po_number, r.po_inferred, r.summary, r.net, r.problems AS problem_codes, r.exceptions, r.model, d.name AS decided_by, d.reason AS decision_reason, d.decided_at"""


def recent(limit=None, states=None, vendor_id=None):
    with database.connect() as conn:
        rows = conn.execute(f"""SELECT {SUMMARY_COLUMNS} FROM runs r LEFT JOIN decisions d ON d.run_id = r.id
            WHERE (%(states)s::text[] IS NULL OR r.state = ANY(%(states)s)) AND (%(vendor)s::text IS NULL OR r.vendor_id = %(vendor)s) ORDER BY r.id DESC LIMIT %(limit)s""",
            {"states": states, "limit": limit, "vendor": vendor_id}).fetchall()
    for run in rows:
        run["outcome"] = _outcome(run)
    return rows


def _outcome(run):
    """The main reason, or the final decision, for lists."""
    if run["state"] == "approved":
        return f"Approved by {run['decided_by']}"
    if run["state"] == "rejected":
        return f"Rejected by {run['decided_by']}: {run['decision_reason']}"
    return "Checks in progress" if run["state"] == "running" else run["summary"]


def approved_numbers():
    """{(vendor, invoice number)} already approved. The sample list uses it to show whether a requirement is met."""
    with database.connect() as conn:
        return {(r["vendor_id"], r["invoice_number"]) for r in conn.execute("SELECT vendor_id, invoice_number FROM runs WHERE state = 'approved'").fetchall()}


def counts():
    with database.connect() as conn:
        found = {r["state"]: r["n"] for r in conn.execute("SELECT state, count(*) AS n FROM runs GROUP BY state").fetchall()}
    return {state: found.get(state, 0) for state in STATES}


def get(run_id):
    """Everything about one run except its files, or None."""
    with database.connect() as conn:
        run = conn.execute(f"SELECT {SUMMARY_COLUMNS}, r.attempt, r.reading, r.matches, r.charges FROM runs r LEFT JOIN decisions d ON d.run_id = r.id WHERE r.id = %s", [run_id]).fetchone()
        if not run:
            return None
        run["pages"] = conn.execute("SELECT page, width, height FROM run_pages WHERE run_id = %s ORDER BY page", [run_id]).fetchall()
        run["steps"] = conn.execute("SELECT * FROM run_steps WHERE run_id = %s ORDER BY position", [run_id]).fetchall()
        run["events"] = conn.execute("SELECT at, text FROM run_events WHERE run_id = %s ORDER BY id", [run_id]).fetchall()
        run["changes"] = conn.execute("SELECT * FROM balance_changes WHERE run_id = %s ORDER BY line_number", [run_id]).fetchall()
        run["calls"] = conn.execute("SELECT name, reason, details, at FROM resolutions WHERE run_id = %s AND NOT resolves ORDER BY id", [run_id]).fetchall()
    titles = dict(checks.STEPS)
    for step in run["steps"]:
        step["title"] = titles[step["key"]]
    run["results"] = {s["key"]: s["result"] for s in run["steps"] if s["result"]}
    run["problems"] = checks.all_problems(run["results"])
    run["outcome"] = _outcome(run)
    run["fields"] = run["reading"]["fields"] if run["reading"] else {}
    return run


def page_image(run_id, number):
    with database.connect() as conn:
        found = conn.execute("SELECT image FROM run_pages WHERE run_id = %s AND page = %s", [run_id, number]).fetchone()
    return found and found["image"]


def pdf_file(run_id):
    with database.connect() as conn:
        found = conn.execute("SELECT pdf FROM runs WHERE id = %s", [run_id]).fetchone()
    return found and found["pdf"]
