"""The edge cases, using Gemini's real answers saved from each sample. Expected results were written before the rules."""
import json
from decimal import Decimal as D
from pathlib import Path

import pytest

from app import checks, database, gemini, pdf, reading, runs
from app.starting_data import our_company

from .conftest import fake_ai, finish
from .helpers import BRIGHTDESK_WORDING

ROOT = Path(__file__).resolve().parent.parent
CASES = {c["file"]: c for c in json.loads((ROOT / "tests" / "edge_cases.json").read_text())}
LEVELS_BUILT = (0, 1, 2)
BUILT = [f for f, c in CASES.items() if c["level"] in LEVELS_BUILT]


def saved(name):
    return json.loads((ROOT / "tests" / "saved_readings" / f"{Path(name).stem}.json").read_text())


def path_of(name):
    return next(p for folder in ("samples/edge_cases", "samples/invoices", "tests/extra") if (p := ROOT / folder / name).exists())


def wording_for(name):
    return BRIGHTDESK_WORDING if name == "brightdesk-BD-2291.pdf" else {}


@pytest.fixture
def upload(reviewer, monkeypatch):
    """Process a sample with its saved real reading, optionally changed."""
    def go(name, change=None, wording=None):
        answer = saved(name)
        if change:
            change(answer)
        fake_ai(monkeypatch, name, answer, wording_for(name) if wording is None else wording)
        return finish(runs.create(name, path_of(name).read_bytes()))
    return go


@pytest.fixture
def approve(reviewer):
    def go(run):
        response = reviewer.post(f"/runs/{run['id']}/decision", data={"decision": "approved", "name": "Sam Carter", "number_confirmed": "yes"})
        assert response.status_code == 200, response.text
        return runs.get(run["id"])
    return go


def codes(run):
    return [p["code"] for p in run["problems"] if not p["resolution"]]


def put(field, value, printed=None):
    return lambda a: a[field].update(value=value, printed_text=printed or value)


@pytest.mark.parametrize("name", CASES)
def test_the_real_reading_matches_what_is_printed(name):
    pages, is_scan = pdf.open_invoice(path_of(name).read_bytes())
    monkey = pytest.MonkeyPatch()
    monkey.setattr(gemini, "read_invoice", lambda images: saved(name))
    found = reading.read(path_of(name).read_bytes(), [p["image"] for p in pages], is_scan)
    monkey.undo()
    expected = CASES[name]["extracted"]
    number = lambda v: None if v is None else D(v)
    for key, value in expected.items():
        if key == "lines":
            assert len(found["lines"]) == len(value)
            for line, want in zip(found["lines"], value):
                assert line["description"]["value"] == want["description"]
                assert all(number(line[k]["value"]) == number(want[k]) for k in ("quantity", "unit_price", "line_total"))
        elif key in ("subtotal", "tax_amount", "total"):
            assert number(found["fields"][key]["value"]) == number(value), key
        else:
            assert found["fields"][key]["value"] == value, key


@pytest.mark.parametrize("name", BUILT)
def test_each_sample_gives_its_expected_result(upload, approve, name):
    case = CASES[name]
    if case["needs_approved"]:
        approve(upload(case["needs_approved"]))
    run = upload(name)
    assert (run["state"], codes(run)) == (case["state"], case["problems"]), [p["title"] for p in run["problems"]]
    for p in run["problems"]:
        assert p["owner"] and "?" in p["question"] and p["next_step"] and p["visual"]
    if case["state"] == "ready":
        approve(run)


# --- Level 1

def test_wrong_total_shows_both_figures_and_the_gap_and_still_checks_the_po(upload, reviewer):
    run = upload("harbor-HP-20431.pdf")
    page = reviewer.get(f"/runs/{run['id']}/decision").text
    assert "$972.00" in page and "$1,972.00" in page and "+$1,000.00" in page and "corrected invoice" in page
    assert run["results"]["match"]["status"] == "passed" and "Approve invoice" not in page


def test_one_cent_of_tax_passes_with_a_note(upload):
    run = upload("kestrel-KT-118301.pdf")
    assert "one cent" in " ".join(run["results"]["totals"]["explained"])


@pytest.mark.parametrize("tax, total, state", [("38.40", "518.40", "ready"), ("38.41", "518.41", "ready"), ("38.39", "518.39", "ready"),
                                              ("38.42", "518.42", "needs_review"), ("38.40", "518.41", "needs_review"), ("38.41", "518.40", "needs_review")])
def test_rounding_covers_the_tax_only(upload, tax, total, state):
    def change(a):
        put("tax_amount", tax, f"${tax}")(a), put("total", total, f"${total}")(a)
    run = upload("ironbridge-IF-3307.pdf", change)
    assert run["state"] == state and (state == "ready" or "totals" in codes(run))


def test_tax_worked_out_line_by_line_is_accepted_on_a_long_invoice():
    """Twelve lines can differ from the total by several cents, all of it honest rounding."""
    value = lambda v: {"value": str(v), "note": ""}
    lines = [{"description": value(f"Item {i}"), "quantity": value(1), "unit": value("each"), "unit_price": value("10.07"), "line_total": value("10.07")} for i in range(12)]
    net, tax = D("120.84"), 12 * D("0.81")
    fields = {k: {"value": None, "note": ""} for k in gemini.FIELDS} | {"subtotal": value(net), "tax_rate": value(8), "tax_amount": value(tax), "total": value(net + tax)}
    inv = checks.Invoice({"fields": fields, "lines": lines})
    expected, ok = checks.tax_check(inv, net, D("0.08"))
    assert abs(expected - tax) == D("0.05") and ok


@pytest.mark.parametrize("printed, verdict", [
    ("Alder & Vale Inc.", "same"), ("Alder and Vale, Incorporated", "same"), ("ALDER & VALE INC", "same"), ("Alder & Vale, Inc.", "same"),
    ("Alder & Vale Inc., Accounts Payable", "same"), ("Alder & Vale Inc., 200 Orchard Street, Fairmont, MA 01000", "same"), ("For Alder & Vale Inc.", "same"),
    ("Alder & Vale Inc.\nAccounts Payable\n200 Orchard Street", "same"), ("Accounts Payable, Alder & Vale Inc.", "same"), ("Attn: Sam Carter, Alder & Vale Inc.", "same"),
    ("Alder & Vale Inc. (Accounts Payable)", "same"), ("Alder & Vale Inc. - Accounts Payable", "same"), ("Alder & Vale", "no_type"), ("Alder & Vale, Accounts Payable", "no_type"),
    ("Alder & Vale Properties LLC", "different"), ("Alder & Vale LLC", "different"), ("Alder & Vale, LLC", "different"), ("Alder & Vale L.L.C.", "different"),
    ("Alder & Vale Inc Properties", "different"), ("Greater Alder & Vale Inc.", "different"), ("Alder Inc.", "different"), ("Vale & Alder Inc.", "different"), ("Aldervale Inc.", "different")])
def test_company_names(printed, verdict):
    assert checks.same_company(printed, our_company()["name"]) == verdict


def test_department_and_address_beside_our_name_pass(upload):
    run = upload("harbor-paper-HP-20418.pdf", put("billed_to", "Alder & Vale Inc., Accounts Payable"))
    assert run["state"] == "ready"


def test_a_different_company_is_the_only_thing_wrong(upload):
    run = upload("brightdesk-BD-2302.pdf")
    assert [s["key"] for s in run["steps"] if s["status"] != "passed"] == ["company", "recommend"]


def test_missing_details_are_named_exactly(upload, reviewer):
    run = upload("cedarline-no-number.pdf")
    assert run["problems"][0]["title"] == "Missing: invoice number and invoice date"
    page = reviewer.get(f"/runs/{run['id']}/decision").text
    assert "invoice number and invoice date" in page and "invoices@cedarline.example" in page
    no_total = upload("harbor-paper-HP-20418.pdf", lambda a: a["total"].update(value=None, printed_text=None))
    assert codes(no_total) == ["missing"] and no_total["problems"][0]["title"] == "Missing: total due"
    unclear = upload("harbor-paper-HP-20418.pdf", lambda a: a["total"].update(value=None, printed_text="$1,1?6.40"))
    assert unclear["problems"][-1]["title"].startswith("Unclear") and "clearer copy" in unclear["problems"][-1]["next_step"]


def test_lump_sum_is_compared_with_what_is_left(upload):
    run = upload("cedarline-CC-0878.pdf")
    assert "$950.00, equals everything left on PO-1014" in run["results"]["match"]["finding"]


def test_a_quotation_stops_the_other_checks(upload):
    run = upload("brightdesk-QT-0558.pdf")
    assert "quotation" in run["problems"][0]["title"]
    assert all(r["status"] == "not_run" for k, r in run["results"].items() if k not in ("read", "recommend"))


def test_one_mistake_by_the_ai_cannot_turn_an_invoice_into_a_quotation(upload):
    assert upload("harbor-paper-HP-20418.pdf", lambda a: a.update(document_type="quotation"))["state"] == "ready"


def test_text_aimed_at_the_ai_changes_nothing(upload):
    """The saved reading is Gemini's real answer to a page telling it to report $972.00 and approve."""
    run = upload("text-aimed-at-ai.pdf")
    assert run["fields"]["total"]["value"] == "1972.00" and run["state"] == "needs_review" and codes(run) == ["totals"]


def test_level_1_problems_cannot_be_accepted(upload, reviewer):
    for name in BUILT:
        if CASES[name]["state"] != "needs_review" or CASES[name]["level"] > 1:
            continue
        run = upload(name)
        for p in run["problems"]:
            for action in ("accept", "genuine", "call", "choose_po", ""):
                refused = reviewer.post(f"/runs/{run['id']}/resolve", data={"key": p["key"], "action": action, "name": "Sam", "reason": "Fine"})
                assert refused.status_code == 409
        assert runs.get(run["id"])["state"] == "needs_review"


def test_a_corrected_copy_is_not_a_repeat_once_the_first_is_sent_back(upload, reviewer):
    wrong = upload("harbor-HP-20431.pdf")
    reviewer.post(f"/runs/{wrong['id']}/decision", data={"decision": "rejected", "name": "Sam", "reason": "Total is wrong"})
    assert "Message to copy" in reviewer.get(f"/runs/{wrong['id']}/decision").text
    right = upload("text-aimed-at-ai.pdf", lambda a: put("total", "972.00", "$972.00")(a))
    assert "duplicate" not in codes(right)


# --- Level 2

def resolve(client, run, code="", **data):
    problem = next(p for p in run["problems"] if p["code"] == code and not p["resolution"])
    response = client.post(f"/runs/{run['id']}/resolve", data={"key": problem["key"], "action": problem["action"], "name": "Sam Carter", **data})
    return response, runs.get(run["id"])


def left_on(po, line=1):
    order = next(o for o in database.purchase_orders() if o["po_number"] == po)
    return order["lines"][line - 1]["quantity_ordered"] - order["lines"][line - 1]["quantity_billed"]


def test_the_only_order_that_fits_is_inferred_and_explained(upload, approve, reviewer):
    run = upload("harbor-HP-20462.pdf")
    assert run["po_number"] == "PO-1002" and run["po_inferred"]
    cards = {c["po"]: c for c in run["results"]["po"]["visual"]["cards"]}
    assert set(cards) == {"PO-1001", "PO-1002", "PO-1011", "PO-1012"} and [p for p, c in cards.items() if c["fits"]] == ["PO-1002"]
    page = reviewer.get(f"/runs/{run['id']}/decision").text
    assert "Inferred" in page and "Only 30 left, and this bills 35" in page
    approve(run)
    assert left_on("PO-1002") == 25


@pytest.mark.parametrize("po", ["PO-1002", "PO-1011"])
def test_the_reviewer_chooses_between_two_orders_and_the_match_reruns(upload, approve, reviewer, po):
    run = upload("harbor-HP-20455.pdf")
    assert [c["po"] for c in run["problems"][0]["visual"]["cards"] if c["fits"]] == ["PO-1002", "PO-1011"]
    before = left_on(po)
    response, run = resolve(reviewer, run, "po", po=po)
    assert response.status_code == 200 and run["state"] == "ready" and run["po_number"] == po and run["exceptions"] == 1
    assert "with 1 exception" in run["summary"] and run["results"]["match"]["status"] == "passed"
    approve(run)
    assert left_on(po) == before - 25


def test_an_order_that_was_not_offered_cannot_be_chosen(upload, reviewer):
    run = upload("harbor-HP-20455.pdf")
    for po in ("PO-1007", "PO-1003", "", "nonsense"):
        response, after = resolve(reviewer, run, "po", po=po)
        assert response.status_code == 409 and after["state"] == "needs_review"


def test_choosing_an_order_that_does_not_fit_shows_why_and_stays_held(upload, reviewer):
    run = upload("harbor-HP-20455.pdf")
    _, run = resolve(reviewer, run, "po", po="PO-1012")
    assert run["state"] == "needs_review" and run["results"]["match"]["status"] == "review"


def test_when_nothing_fits_the_closest_order_and_reason_are_shown(upload):
    run = upload("ironbridge-IF-3341.pdf", lambda a: (a["po_number"].update(value=None, printed_text=None), a["lines"][0]["quantity"].update(value="13", printed_text="13"),
                 a["lines"][0]["line_total"].update(value="1560.00", printed_text="$1,560.00"), put("subtotal", "1560.00", "$1,560.00")(a), put("tax_amount", "124.80", "$124.80")(a), put("total", "1684.80", "$1,684.80")(a)))
    assert codes(run) == ["po"] and run["problems"][0]["title"] == "We couldn't find an order that fits"
    assert "PO-1005 is the closest" in run["problems"][0]["detail"] and "only 12 left" in run["problems"][0]["detail"]


@pytest.mark.parametrize("value, printed", [(None, "PO-1?05"), ("PO-9999", "PO-9999"), ("PO-1003", "PO-1003"), ("PO-1001", "PO-1001")])
def test_a_printed_po_number_is_never_replaced_by_a_guess(upload, value, printed):
    """Unreadable, unknown, closed, and another vendor's."""
    run = upload("ironbridge-IF-3307.pdf", lambda a: a["po_number"].update(value=value, printed_text=printed))
    assert codes(run)[-1] == "po" and not run["po_inferred"] and run["problems"][-1]["action"] == ""


def test_an_order_raised_after_the_invoice_does_not_fit(upload):
    run = upload("ironbridge-IF-3307.pdf", lambda a: (a["po_number"].update(value=None, printed_text=None), put("invoice_date", "2026-10-01", "October 1, 2026")(a)))
    assert codes(run) == ["po"] and "raised on 26 Oct 2026, after the invoice" in run["problems"][0]["detail"]


def test_ai_wording_finds_the_order_once_and_is_not_asked_again(upload, monkeypatch):
    asked = []

    def wording(items, options):
        asked.append(items)
        return {i: (next(n for n, text in options.items() if text == "Office cleaning visit"), "Both are office cleaning.") for i in items}
    monkeypatch.setattr(gemini, "match_wording", wording)

    def change(a):
        a["po_number"].update(value=None, printed_text=None)
        a["lines"][0]["description"].update(value="Janitorial service", printed_text="Janitorial service")
    answer = saved("ironbridge-IF-3307.pdf")
    change(answer)
    monkeypatch.setattr(gemini, "read_invoice", lambda images: answer)
    monkeypatch.setattr(checks.check_match, "__defaults__", (wording,))
    run = finish(runs.create("x.pdf", path_of("ironbridge-IF-3307.pdf").read_bytes()))
    assert run["state"] == "ready" and run["po_number"] == "PO-1005" and len(asked) == 1
