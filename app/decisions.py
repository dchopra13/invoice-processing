"""A person's decision, and the PO balance update that follows an approval."""
from decimal import Decimal

from psycopg.types.json import Jsonb

from . import checks, database, runs


class Refused(Exception):
    """The decision was not recorded. The message is safe to show."""


def preview(run):
    """Lines of the matched PO with what is left now and after this invoice."""
    if not run["matches"]:
        return []
    billed = {m["line_number"]: Decimal(m["quantity"]) for m in run["matches"]}
    with database.connect() as conn:
        lines = conn.execute("SELECT * FROM po_lines WHERE po_number = %s ORDER BY line_number", [run["po_number"]]).fetchall()
    return [_change(line, billed.get(line["line_number"], Decimal(0))) for line in lines]


def _change(line, quantity):
    left = line["quantity_ordered"] - line["quantity_billed"]
    return {"line_number": line["line_number"], "description": line["description"], "unit": line["unit"],
            "unit_price": line["unit_price"], "left_before": left, "left_after": left - quantity}


def decide(run_id, decision, name, reason, number_confirmed):
    name, reason = " ".join(name.split())[:80], reason.strip()[:500]
    if decision not in ("approved", "rejected"):
        raise Refused("Please choose Approve or Reject.")
    if not name:
        raise Refused("Please enter your name.")
    if decision == "rejected" and not reason:
        raise Refused("Please give a reason for rejecting this invoice.")

    with database.connect() as conn:  # everything below is saved together, or not at all
        conn.execute("SELECT pg_advisory_xact_lock(%s)", [database.LOCK])
        run = conn.execute("SELECT id, state, vendor_id, invoice_number, po_number, matches, is_scan FROM runs WHERE id = %s FOR UPDATE", [run_id]).fetchone()
        if not run:
            raise Refused("This invoice no longer exists. The demo may have been reset.")
        if run["state"] in ("approved", "rejected"):
            raise Refused(f"This invoice has already been {run['state']}.")
        if run["state"] not in ("ready", "needs_review"):
            raise Refused("This invoice hasn't finished its checks, so it can't be decided yet.")
        if decision == "approved":
            if run["state"] != "ready":
                raise Refused("This invoice needs review, so it can't be approved yet.")
            if run["is_scan"] and not number_confirmed:
                raise Refused("Please confirm the invoice number against the close-up before approving.")
            _update_balance(conn, run)
            runs._event(conn, run_id, f"Approved by {name}")
            runs._event(conn, run_id, f"{run['po_number']} balance updated")
        else:
            runs._event(conn, run_id, f"Rejected by {name}. {reason}")
        conn.execute("INSERT INTO decisions (run_id, decision, name, reason, number_confirmed) VALUES (%s, %s, %s, %s, %s)",
                     [run_id, decision, name, reason, bool(run["is_scan"] and number_confirmed)])
        conn.execute("UPDATE runs SET state = %s, updated_at = now() WHERE id = %s", [decision, run_id])


def resolve(run_id, key, action, name, reason, details=None):
    """Record how a reviewer dealt with one problem, then run the checks again.

    Only the action agreed for that kind of problem is accepted, and only for the exact problem shown.
    """
    name, reason, details = " ".join(name.split())[:80], reason.strip()[:500], details or {}
    if not name:
        raise Refused("Please enter your name.")
    with database.connect() as conn:
        conn.execute("SELECT pg_advisory_xact_lock(%s)", [database.LOCK])
        run = conn.execute("SELECT state FROM runs WHERE id = %s FOR UPDATE", [run_id]).fetchone()
        if not run:
            raise Refused("This invoice no longer exists. The demo may have been reset.")
        if run["state"] != "needs_review":
            raise Refused("This invoice isn't waiting for review any more.")
        found = [p for r in conn.execute("SELECT result FROM run_steps WHERE run_id = %s AND result IS NOT NULL", [run_id]).fetchall()
                 for p in r["result"].get("problems", []) if p["key"] == key and not p["resolution"]]
        if not found:
            raise Refused("That problem has changed or was already dealt with. Please look at it again.")
        problem = found[0]
        if not problem["action"] or action != problem["action"]:
            raise Refused("This problem can't be accepted. Reject the invoice, or ask for a corrected one.")
        if action == "call" and conn.execute("SELECT 1 FROM resolutions WHERE run_id = %s AND problem_key = %s AND details->>'outcome' = 'denied'", [run_id, key]).fetchone():
            raise Refused("The vendor has already said these bank details aren't theirs. Please reject this invoice.")
        resolves, event = RESOLVERS[action](problem, name, reason, details)
        conn.execute("INSERT INTO resolutions (run_id, problem_key, action, resolves, name, reason, details) VALUES (%s, %s, %s, %s, %s, %s, %s)",
                     [run_id, key, action, resolves, name, reason, Jsonb(details)])
        runs._event(conn, run_id, event)
    runs.recheck(run_id)


# How each action is checked. Each returns (whether it resolves the problem, the timeline entry).
def _choose_po(problem, name, reason, details):
    offered = [card["po"] for card in problem["visual"]["cards"]]
    if details.get("po") not in offered:
        raise Refused("Please choose one of the purchase orders shown.")
    return True, f"{name} chose {details['po']}" + (f". {reason}" if reason else "")


def _accept(problem, name, reason, details):
    if not reason:
        raise Refused("Please give a reason for accepting this.")
    return True, f"{name} accepted: {problem['title']}. {reason}"


def _genuine(problem, name, reason, details):
    if not reason:
        raise Refused("Please say how you know this is a separate bill.")
    return True, f"{name} marked it as genuine. {reason}"


def _call(problem, name, reason, details):
    """Only a confirmed call resolves a bank problem. Other outcomes are recorded, and the invoice stays held."""
    outcomes = {"confirmed": "the vendor confirmed the new details", "denied": "the vendor said the details aren't theirs", "no_answer": "nobody could confirm"}
    if details.get("outcome") not in outcomes:
        raise Refused("Please record the outcome of the call.")
    if not details.get("spoke_to") and details["outcome"] != "no_answer":
        raise Refused("Please record who you spoke to.")
    if not details.get("called_at"):
        raise Refused("Please record when you called.")
    who = details.get("spoke_to") or "no one"
    when = details["called_at"].replace("T", " at ")
    return details["outcome"] == "confirmed", f"{name} called {problem['visual']['phone']} on {when} and spoke to {who}: {outcomes[details['outcome']]}" + (f". {reason}" if reason else "")


RESOLVERS = {"choose_po": _choose_po, "accept": _accept, "genuine": _genuine, "call": _call}


def _update_balance(conn, run):
    """Check again that nothing has changed since the checks ran, then reduce what is left on the PO."""
    _check_for_repeats(conn, run)
    order = conn.execute("SELECT status FROM purchase_orders WHERE po_number = %s", [run["po_number"]]).fetchone()
    if not order or order["status"] != "open" or not run["matches"]:
        raise Refused(f"{run['po_number']} is no longer open. Nothing was changed.")
    lines = {line["line_number"]: line for line in conn.execute(
        "SELECT * FROM po_lines WHERE po_number = %s ORDER BY line_number FOR UPDATE", [run["po_number"]]).fetchall()}
    billed = {m["line_number"]: Decimal(m["quantity"]) for m in run["matches"]}
    increases = {m["line_number"]: Decimal(m.get("increase", 0)) for m in run["matches"]}
    _check_price_limit(conn, run, lines, sum(increases.values()))
    for number, line in lines.items():
        change = _change(line, billed.get(number, Decimal(0)))
        if change["left_after"] < 0:
            raise Refused(f"Another invoice has since used up {run['po_number']}. Nothing was changed. Reject this one, or check it with the PO owner.")
        conn.execute("UPDATE po_lines SET quantity_billed = quantity_billed + %s WHERE po_number = %s AND line_number = %s",
                     [billed.get(number, Decimal(0)), run["po_number"], number])
        conn.execute("""INSERT INTO balance_changes (run_id, po_number, line_number, description, unit, unit_price, left_before, left_after, price_increase)
                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)""",
                     [run["id"], run["po_number"], number, *(change[k] for k in ("description", "unit", "unit_price", "left_before", "left_after")), increases.get(number, 0)])


def _check_for_repeats(conn, run):
    """Look again for the same invoice, or a near match, among those approved since the checks ran."""
    full = conn.execute("SELECT reading, items FROM runs WHERE id = %s", [run["id"]]).fetchone()
    settled = {r["problem_key"] for r in conn.execute("SELECT problem_key FROM resolutions WHERE run_id = %s AND resolves", [run["id"]]).fetchall()}
    inv = checks.Invoice(full["reading"])
    vendor = {"name": "the vendor"}
    found = checks.check_repeat(inv, vendor, runs.other_invoices(conn, run["id"], run["vendor_id"], approved_only=True), full["items"])
    for problem in found.problems:
        if problem.key not in settled:
            what = "Another invoice with this number" if "already used" in problem.title else "A very similar invoice"
            raise Refused(f"{what} has since been approved. Nothing was changed. Check this invoice again to compare them.")


def _check_price_limit(conn, run, lines, rise):
    """Another approval may have used up the allowance since the checks ran. Accepted increases have already been agreed."""
    if not rise or conn.execute("SELECT 1 FROM resolutions WHERE run_id = %s AND resolves AND problem_key LIKE 'price%%'", [run["id"]]).fetchone():
        return
    spent = sum((h["increase"] for h in runs.approved_history(conn, run["po_number"])), Decimal(0))
    value = sum(line["quantity_ordered"] * line["unit_price"] for line in lines.values())
    if spent + rise > min(checks.cents(value * checks.PRICE_ALLOWANCE), Decimal(100)):
        raise Refused(f"Price increases on {run['po_number']} have since reached the limit. Nothing was changed. Check this invoice again.")


def confirm_saved(run_id):
    """Read the balance back on a new connection. Later approvals may lower it further, but never raise it."""
    with database.connect() as conn:
        rows = conn.execute("""SELECT c.left_after, l.quantity_ordered - l.quantity_billed AS left_now, c.po_number
            FROM balance_changes c JOIN runs r ON r.id = c.run_id AND r.state = 'approved'
            LEFT JOIN po_lines l ON l.po_number = c.po_number AND l.line_number = c.line_number WHERE c.run_id = %s""", [run_id]).fetchall()
        saved = bool(rows) and all(r["left_now"] is not None and r["left_now"] <= r["left_after"] for r in rows)
        runs._event(conn, run_id, f"{rows[0]['po_number']} balance read back and confirmed" if saved else "The saved PO balance could not be confirmed")
    return saved
