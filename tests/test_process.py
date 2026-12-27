"""Whole journeys through the real app and a real database. Only Gemini's answers are faked."""
from decimal import Decimal as D

import pytest

from app import database, decisions, gemini, runs

from .conftest import finish
from .helpers import BRIGHTDESK, CEDARLINE, HARBOR, IRONBRIDGE, KESTREL, KEYS, ai_answer, pdf_bytes

STEPS = {"extract": "read", "vendor": "vendor", "totals_and_tax": "totals", "repeat_invoice": "repeat", "find_po": "po", "match_po": "match"}


def approve(client, run, **extra):
    return client.post(f"/runs/{run['id']}/decision", data={"decision": "approved", "name": "Sam Carter", **extra})


def left(po):
    order = next(o for o in database.purchase_orders() if o["po_number"] == po)
    return {l["line_number"]: l["quantity_ordered"] - l["quantity_billed"] for l in order["lines"]}, order["value_left"]


def status(run):
    return {s["key"]: s["status"] for s in run["steps"]}


@pytest.mark.parametrize("name", KEYS)
def test_every_sample_gives_the_outcome_in_the_answer_key(process, reviewer, name):
    key, run = KEYS[name], process(name)
    assert run["state"] == "ready", run["results"]
    assert {k: status(run)[v] for k, v in STEPS.items()} == {k: "passed" for k in key["checks"]}
    assert (run["vendor_id"], run["po_number"]) == (key["vendor_id"], key["matched_po"])
    assert run["is_scan"] == bool(key.get("reviewer_must_confirm_number"))
    explained = sum(len(r["explained"]) for r in run["results"].values())
    assert explained == len(key["explained_differences"])
    page = approve(reviewer, run, number_confirmed="yes")
    assert "read the new balance back" in page.text
    after = key["po_after_approval"]
    quantities, value = left(key["matched_po"])
    assert quantities == {r["po_line"]: D(r["quantity"]) for r in after["remaining"]} and value == D(after["remaining_value"])


def test_brightdesk_explains_every_difference(process, reviewer):
    page = reviewer.get(f"/runs/{process(BRIGHTDESK)['id']}/decision").text
    for text in ("BrightDesk Office Supplies LLC", "00-7319054", "Ergonomic task chair (black)", "Workstation desk, 1400 mm", "4 × Office chair, black", "$600.00"):
        assert text in page


def test_same_invoice_twice_needs_review_and_cannot_be_approved(process, reviewer):
    first = process(HARBOR)
    approve(reviewer, first)
    second = process(HARBOR)
    assert second["state"] == "needs_review" and status(second)["repeat"] == "review"
    assert "already used" in second["summary"] and second["results"]["repeat"]["link"]["run"] == first["id"]
    page = reviewer.get(f"/runs/{second['id']}/decision").text
    assert "Approve invoice" not in page and "Reject invoice" in page
    assert approve(reviewer, second).status_code == 409 and left("PO-1001")[1] == 0


def test_a_rejected_invoice_can_be_sent_again(process, reviewer):
    first = process(HARBOR)
    reviewer.post(f"/runs/{first['id']}/decision", data={"decision": "rejected", "name": "Sam", "reason": "Wrong address"})
    assert left("PO-1001")[1] == 1080 and process(HARBOR)["state"] == "ready"


def test_two_waiting_copies_can_never_both_be_approved(process, reviewer):
    first, second = process(HARBOR), process(HARBOR)
    reviewer.post(f"/runs/{first['id']}/decision", data={"decision": "rejected", "name": "Sam", "reason": "Older copy"})
    assert reviewer.post(f"/runs/{second['id']}/retry").status_code == 200
    second, third = finish(second["id"]), process(HARBOR)
    assert second["state"] == "ready" and third["state"] == "needs_review"
    with database.connect() as conn:  # pretend the third had slipped through
        conn.execute("UPDATE runs SET state = 'ready' WHERE id = %s", [third["id"]])
    assert approve(reviewer, second).status_code == 200
    refused = approve(reviewer, third)
    assert refused.status_code == 409 and "since been approved" in refused.text


def test_gemini_failure_is_an_error_with_retry_and_no_recommendation(process, reviewer):
    run = process(HARBOR, answer=gemini.AIProblem("Gemini's free usage limit has been reached."))
    assert run["state"] == "error" and status(run)["read"] == "error" and status(run)["recommend"] == "not_run"
    page = reviewer.get(f"/runs/{run['id']}").text
    assert "Retry" in page and "free usage limit" in page and "recommend approving" not in page
    assert approve(reviewer, run).status_code == 409


def test_retry_after_a_wording_failure_keeps_the_reading(process, reviewer, monkeypatch):
    run = process(BRIGHTDESK, wording=gemini.AIProblem("Gemini is overloaded."))
    assert run["state"] == "error" and status(run)["match"] == "error"
    monkeypatch.setattr(gemini, "read_invoice", lambda images: pytest.fail("The invoice was read twice"))
    monkeypatch.setattr(runs.checks.check_match, "__defaults__", (lambda a, b: {1: (1, "Same"), 2: (2, "Same")},))
    reviewer.post(f"/runs/{run['id']}/retry")
    assert finish(run["id"])["state"] == "ready"


def test_a_bug_in_a_check_is_an_error_not_an_approval(process, monkeypatch):
    monkeypatch.setattr(runs.checks, "check_totals", lambda inv: 1 / 0)
    run = process(HARBOR)
    assert run["state"] == "error" and "Nothing was approved" in run["summary"]


@pytest.mark.parametrize("changes, step", [
    ({"invoice_number": None}, "read"), ({"total": "518.41"}, "totals"), ({"vendor_tax_id": "00-0000000"}, "vendor"),
    ({"po_number": "PO-9999"}, "po"), ({"po_number": "PO-1009"}, "po"), ({"service_end": "2027-03-31"}, "match")])
def test_any_failed_check_needs_review_with_an_owner_and_question(process, changes, step):
    run = process(IRONBRIDGE, answer=ai_answer(IRONBRIDGE, **changes))
    result = run["results"][step]
    assert run["state"] == "needs_review" and result["status"] == "review" and run["matches"] is None
    assert result["owner"] and "?" in result["question"]


def test_different_name_without_matching_tax_id_is_not_accepted(process):
    run = process(IRONBRIDGE, answer=ai_answer(IRONBRIDGE, vendor_name="Ironbridge Cleaning", vendor_tax_id=None))
    assert run["state"] == "needs_review" and status(run)["vendor"] == "review"


def test_ai_wording_match_does_not_override_price(process):
    swapped = {1: (2, "Looks similar."), 2: (1, "Looks similar.")}
    run = process(BRIGHTDESK, wording=swapped)
    assert run["state"] == "needs_review" and status(run)["match"] == "review" and run["matches"] is None


def test_scan_needs_the_invoice_number_confirmed(process, reviewer):
    run = process(IRONBRIDGE)
    page = reviewer.get(f"/runs/{run['id']}/decision").text
    assert "Confirm the invoice number" in page and "IF-3307" in page
    assert reviewer.get(f"/runs/{run['id']}/number.jpg").content[:2] == b"\xff\xd8"
    refused = approve(reviewer, run)
    assert refused.status_code == 409 and "confirm the invoice number" in refused.text and left("PO-1005")[1] == 2040
    assert approve(reviewer, run, number_confirmed="yes").status_code == 200 and left("PO-1005")[1] == 1560
    assert "Confirm the invoice number" not in reviewer.get(f"/runs/{process(HARBOR)['id']}/decision").text


def test_decisions_need_a_name_and_rejections_a_reason(process, reviewer):
    run = process(HARBOR)
    assert "enter your name" in reviewer.post(f"/runs/{run['id']}/decision", data={"decision": "approved", "name": "  "}).text
    assert "give a reason" in reviewer.post(f"/runs/{run['id']}/decision", data={"decision": "rejected", "name": "Sam"}).text
    assert left("PO-1001")[1] == 1080


def test_approving_twice_reduces_the_balance_once(process, reviewer):
    run = process(BRIGHTDESK)
    assert approve(reviewer, run).status_code == 200 and approve(reviewer, run).status_code == 409
    assert left("PO-1007")[1] == 600


def test_approval_is_refused_if_the_po_was_used_up_meanwhile(process, reviewer):
    run = process(BRIGHTDESK)
    with database.connect() as conn:
        conn.execute("UPDATE po_lines SET quantity_billed = 6 WHERE po_number = 'PO-1007' AND line_number = 1")
    refused = approve(reviewer, run)
    assert refused.status_code == 409 and "used up" in refused.text and left("PO-1007")[1] == 2600


def test_the_page_never_claims_an_unconfirmed_balance(process, reviewer, monkeypatch):
    def broken(run_id):
        raise database.psycopg.OperationalError("lost")
    monkeypatch.setattr(decisions, "confirm_saved", broken)
    page = approve(reviewer, process(HARBOR)).text
    assert "couldn&#39;t confirm" in page or "couldn't confirm" in page


@pytest.mark.parametrize("name, data, message", [
    ("notes.txt", b"hello", "isn't a PDF"), ("fake.pdf", b"hello", "isn't a PDF"), ("empty.pdf", b"", "empty"),
    ("broken.pdf", b"%PDF-1.7 nonsense", "damaged"), ("big.pdf", b"%PDF-" + b"0" * (5 * 1024 * 1024), "larger than 5 MB")])
def test_unusable_files_are_explained_and_nothing_is_saved(reviewer, name, data, message):
    page = reviewer.post("/process", files={"file": (name, data)})
    assert page.status_code == 400 and message in page.text.replace("&#39;", "'") and runs.recent() == []


def test_pdf_and_results_are_saved_in_the_database(process, reviewer):
    run = process(KESTREL)
    assert reviewer.get(f"/runs/{run['id']}/invoice.pdf").content == pdf_bytes(KESTREL)
    assert reviewer.get(f"/runs/{run['id']}/pages/2.jpg").status_code == 200
    page = reviewer.get(f"/runs/{run['id']}").text
    assert "Timeline" in page and "Ethernet cable" in page


def test_live_updates_end_with_the_final_state(process, reviewer):
    run = process(CEDARLINE)
    text = reviewer.get(f"/runs/{run['id']}/events").text
    assert text.count("data:") == 1 and '"finished": true' in text and "step-recommend" in text


def test_dashboard_shows_result_and_reset_clears_everything(process, reviewer):
    approve(reviewer, process(HARBOR))
    process(HARBOR)
    page = reviewer.get("/").text
    assert "PO-1001" in page and "Approved by Sam Carter" in page and "already used" in page and "1 invoice needs your decision" in page
    reviewer.post("/reset", data={"confirm": "yes"})
    assert runs.recent() == [] and left("PO-1001")[1] == 1080 and process(HARBOR)["state"] == "ready"


def test_a_run_reset_midway_stops_quietly(process, reviewer):
    run = process(HARBOR)
    database.reset()
    runs._process(run["id"], 1)
    assert runs.recent() == []


def test_a_run_interrupted_by_a_restart_becomes_an_error(process):
    run = process(HARBOR)
    with database.connect() as conn:
        conn.execute("UPDATE runs SET state = 'running', updated_at = now() - interval '10 minutes'")
        conn.execute("UPDATE run_steps SET status = 'running' WHERE key = 'match'")
    runs.close_stuck()
    run = runs.get(run["id"])
    assert run["state"] == "error" and "restarted" in run["summary"] and status(run)["match"] == "error"
