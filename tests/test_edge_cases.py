"""The edge cases, using Gemini's real answers saved from each sample. Expected results were written before the rules."""
import json
import random
from decimal import Decimal as D
from pathlib import Path

import pytest

from app import checks, database, decisions, gemini, pdf, reading, runs
from app.starting_data import our_company

from .conftest import fake_ai, finish
from .helpers import BRIGHTDESK_WORDING

ROOT = Path(__file__).resolve().parent.parent
CASES = {c["file"]: c for c in json.loads((ROOT / "tests" / "edge_cases.json").read_text())}
LEVELS_BUILT = (0, 1, 2, 3, 4)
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
    def go(name, change=None, wording=None, carrier=None):
        answer = saved(name)
        if change:
            change(answer)
        fake_ai(monkeypatch, name, answer, wording_for(name) if wording is None else wording)
        return finish(runs.create(name, path_of(carrier or name).read_bytes()))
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
    assert "1 exception accepted by a reviewer" in run["summary"] and run["results"]["match"]["status"] == "passed"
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


# --- Level 3

SCAN = "ironbridge-IF-3307.pdf"  # a scan has no text to contradict a changed reading


@pytest.fixture
def carpet(upload):
    """An Ironbridge invoice for carpet cleans on PO-1005, with any lines, on its own date."""
    def go(number, day, *lines, wording=None):
        lines = lines or [("Carpet deep clean", 1, "300.00")]

        def change(a):
            net = sum(q * D(p) for _, q, p in lines)
            tax = checks.cents(net * D("0.08"))
            blank = {"value": None, "printed_text": None, "page": None, "box": None}
            text = lambda v, printed=None: {**blank, "value": str(v), "printed_text": printed or str(v), "page": 1}
            a["lines"] = [{"description": text(d), "quantity": text(q), "unit": blank, "unit_price": text(p, f"${p}"), "line_total": text(q * D(p), f"${q * D(p):,.2f}")} for d, q, p in lines]
            for key, v in (("subtotal", net), ("tax_amount", tax), ("total", net + tax)):
                a[key] = text(v, f"${v:,.2f}")
            a["invoice_number"] = text(number)
            a["invoice_date"] = a["service_start"] = a["service_end"] = text(f"2026-12-{day:02}", f"December {day}, 2026")
        return upload(SCAN, change, wording=wording or {})
    return go


def test_the_excess_is_isolated_with_its_history(upload, approve, reviewer):
    first = approve(upload("brightdesk-BD-2291.pdf"))
    run = upload("brightdesk-BD-2318.pdf")
    v = run["problems"][0]["visual"]
    assert (v["ordered"], v["billed"], v["this"], v["left"], v["excess"], v["cost"]) == ("10.00", "6.00", "6", "4.00", "2.00", "300.0000")
    assert [(h["number"], h["quantity"], h["run"]) for h in v["history"]] == [("BD-2291", "6.00", first["id"])]
    page = reviewer.get(f"/runs/{run['id']}/decision").text
    assert "10 ordered, 6 already billed, so 4 are left. This invoice bills 6. The excess is 2, worth $300.00" in page and "marcus.bell@aldervale.example" in page
    response, _ = resolve(reviewer, run, "quantity", reason="Fine")
    assert response.status_code == 409


def test_the_last_four_chairs_finish_the_line(upload, approve):
    approve(upload("brightdesk-BD-2291.pdf"))
    approve(upload("brightdesk-BD-2326.pdf"))
    assert left_on("PO-1007") == 0
    assert codes(upload("brightdesk-BD-2318.pdf")) == ["quantity"]


def test_the_same_item_on_two_lines_counts_together(carpet):
    run = carpet("IF-1", 5, ("Carpet deep clean", 1, "300.00"), ("Carpet deep clean", 2, "300.00"))
    assert codes(run) == ["quantity"] and run["problems"][0]["visual"]["this"] == "3"


def test_a_small_increase_passes_with_a_note(upload, approve):
    run = approve(upload("ironbridge-IF-3316.pdf"))
    assert "$3.00 more than the PO price of $300.00. That's 1%" in " ".join(run["results"]["match"]["explained"])
    assert [str(c["price_increase"]) for c in run["changes"] if c["left_before"] != c["left_after"]] == ["3.00"]


@pytest.mark.parametrize("price, state", [("306.00", "ready"), ("306.01", "needs_review"), ("330.00", "needs_review"), ("294.00", "ready"), ("293.99", "needs_review")])
def test_two_percent_either_way(carpet, price, state):
    run = carpet("IF-2", 5, ("Carpet deep clean", 1, price))
    assert run["state"] == state and (state == "ready" or codes(run) == ["price"])


def test_a_reviewer_can_accept_a_price_with_a_reason_and_it_counts(carpet, approve, reviewer):
    run = carpet("IF-3", 5, ("Carpet deep clean", 1, "338.00"))
    response, _ = resolve(reviewer, run, "price")
    assert response.status_code == 409 and "give a reason" in response.text
    _, run = resolve(reviewer, run, "price", reason="Marcus agreed by phone")
    assert run["state"] == "ready" and run["exceptions"] == 1
    approve(run)
    # $38 of the $40.80 limit is used, so a $3 rise that would pass alone is now held
    run = carpet("IF-4", 12, ("Carpet deep clean", 1, "303.00"))
    assert codes(run) == ["price"] and "over the limit" in run["problems"][0]["title"]


def test_the_limit_is_checked_again_at_approval(carpet, approve, reviewer):
    waiting = carpet("IF-5", 5, ("Carpet deep clean", 1, "303.00"))
    big = carpet("IF-6", 12, ("Carpet deep clean", 1, "339.00"))
    _, big = resolve(reviewer, big, "price", reason="Agreed")
    approve(big)
    refused = reviewer.post(f"/runs/{waiting['id']}/decision", data={"decision": "approved", "name": "Sam", "number_confirmed": "yes"})
    assert refused.status_code == 409 and "reached the limit" in refused.text


def test_ai_wording_needs_the_exact_price(carpet):
    same = {1: (2, "Both clean carpets.")}
    assert carpet("IF-7", 5, ("Rug and carpet wash", 1, "300.00"), wording=same)["state"] == "ready"
    run = carpet("IF-8", 12, ("Rug and carpet wash", 1, "303.00"), wording=same)
    assert codes(run) == ["match"] and run["problems"][0]["action"] == ""


def test_only_the_fee_is_in_question_and_can_be_accepted(upload, approve, reviewer):
    run = upload("ironbridge-IF-3324.pdf")
    assert codes(run) == ["charge"] and "The rest of the invoice matches: Carpet deep clean" in run["problems"][0]["detail"]
    _, run = resolve(reviewer, run, "charge", reason="Weekend visit was our request")
    assert run["state"] == "ready" and run["charges"] == [{"description": "Weekend call-out fee", "amount": "45.00"}]
    run = approve(run)
    assert left_on("PO-1005", 2) == 1 and sum(c["price_increase"] for c in run["changes"]) == 0  # the fee uses no price allowance
    page = reviewer.get(f"/runs/{run['id']}/decision").text
    assert "Weekend visit was our request" in page and "Accepted by Sam Carter" in page and "checks passed." not in page.replace("Every other check passed.", "")


def test_accepting_one_problem_leaves_the_others(carpet, reviewer):
    run = carpet("IF-9", 5, ("Carpet deep clean", 3, "300.00"), ("Weekend call-out fee", 1, "45.00"))
    assert codes(run) == ["quantity", "charge"]
    _, run = resolve(reviewer, run, "charge", reason="Agreed")
    assert run["state"] == "needs_review" and codes(run) == ["quantity"]


def test_a_resolution_stops_counting_if_the_problem_changes(carpet, reviewer):
    run = carpet("IF-10", 5, ("Carpet deep clean", 1, "300.00"), ("Weekend call-out fee", 1, "45.00"))
    _, run = resolve(reviewer, run, "charge", reason="Agreed")
    with database.connect() as conn:  # as if the amount in question were different
        conn.execute("UPDATE resolutions SET problem_key = replace(problem_key, '45.00', '40.00')")
    runs.recheck(run["id"])
    assert codes(runs.get(run["id"])) == ["charge"]


def test_a_fee_printed_without_a_quantity_is_a_fee_not_a_lump_sum(carpet, upload):
    def change(a):
        for line in a["lines"][1:]:
            line["quantity"].update(value=None, printed_text=None), line["unit_price"].update(value=None, printed_text=None)
    assert codes(upload("ironbridge-IF-3324.pdf", change)) == ["charge"]


# --- Level 4

NOVEMBER, ALTERED, COPY, DECEMBER = "ironbridge-IF-3307.pdf", "ironbridge-IF-3370.pdf", "ironbridge-IF-3307-rescan.pdf", "ironbridge-IF-3341.pdf"


def test_an_altered_number_is_caught_and_shown_side_by_side(upload, approve, reviewer):
    first = approve(upload(NOVEMBER))
    run = upload(ALTERED)
    v = run["problems"][0]["visual"]
    assert v["other"] == first["id"] and v["changed"] == ["Invoice number"] and v["same"] == 5
    assert v["rows"][0][1] == [["IF-33", False], ["70", True]]
    assert run["results"]["match"]["status"] == "passed"  # nothing else is wrong with it
    page = reviewer.get(f"/runs/{run['id']}/decision").text
    assert "<mark>70</mark>" in page and "<mark>07</mark>" in page and "Mark as genuine" in page


def test_an_exact_copy_of_an_approved_invoice_can_only_be_rejected(upload, approve, reviewer):
    approve(upload(NOVEMBER))
    run = upload(COPY)
    assert run["problems"][0]["action"] == "" and "copy" in run["problems"][0]["detail"]
    for action in ("genuine", "accept"):
        assert reviewer.post(f"/runs/{run['id']}/resolve", data={"key": run["problems"][0]["key"], "action": action, "name": "Sam", "reason": "ok"}).status_code == 409
    page = reviewer.get(f"/runs/{run['id']}/decision").text
    assert "Mark as genuine" not in page and "Approve invoice" not in page


def test_a_near_match_can_be_marked_genuine_with_a_reason(upload, approve, reviewer):
    approve(upload(NOVEMBER))
    run = upload(ALTERED)
    assert resolve(reviewer, run, "duplicate")[0].status_code == 409
    _, run = resolve(reviewer, run, "duplicate", reason="Two crews came in November; confirmed with Marcus")
    assert run["state"] == "ready"
    approve(run)


def test_december_is_a_separate_invoice_in_either_order(upload, approve):
    approve(upload(DECEMBER))
    assert approve(upload(NOVEMBER))["state"] == "approved"
    assert left_on("PO-1005") == 4


@pytest.mark.parametrize("a, b", [("IF-3307", "IF 3307"), ("IF-3307", "if3307"), ("IF-3307", "IF-33O7"), ("INV-1058", "INV-lOSB")])
def test_punctuation_and_lookalikes_do_not_make_a_new_number(a, b):
    assert checks.number_key(a) == checks.number_key(b)


def paper(number, day_, quantity=10, period=None):
    """A minimal invoice for comparing, with or without service dates."""
    v = lambda x: {"value": None if x is None else str(x), "note": "", "printed": None}
    fields = {k: v(None) for k in gemini.FIELDS} | {"invoice_number": v(number), "invoice_date": v(day_), "total": v(quantity * 45)}
    if period:
        fields |= {"service_start": v(period[0]), "service_end": v(period[1])}
    line = {"description": v("Copy paper"), "quantity": v(quantity), "unit": v(None), "unit_price": v("45"), "line_total": v(quantity * 45)}
    inv = checks.Invoice({"fields": fields, "lines": [line]})
    return inv, checks.items_of(inv, None, None)


@pytest.mark.parametrize("second, verdict", [
    (paper("HP-100", "2026-12-01"), "exact"), (paper("HP-100", "2026-12-09"), "number"), (paper("HP-100", "2026-12-01", 12), "number"),
    (paper("HP-109", "2026-12-01"), "near"), (paper("HP-100-R", "2026-12-08"), "near"), (paper("HP-1OO", "2026-12-08"), "number"),
    (paper("HP-101", "2026-12-08"), "similar"), (paper("HP-215", "2026-12-08"), "similar"), (paper("HP-109", "2026-12-01", 12), None),
    (paper(None, "2026-12-01"), "near"), (paper(None, None), "similar")])
def test_near_match_rule_without_service_dates(second, verdict):
    assert checks.compare_invoices(*second, *paper("HP-100", "2026-12-01")) == verdict


@pytest.mark.parametrize("number, period, quantity, verdict", [
    ("IF-2", ("2026-11-01", "2026-11-30"), 10, "near"), ("IF-2", ("2026-11-30", "2026-12-30"), 10, "near"), ("IF-2", ("2026-11-01", "2026-11-30"), 3, "near"),
    ("IF-2", ("2026-12-01", "2026-12-31"), 10, None), ("IF-1", ("2026-12-01", "2026-12-31"), 10, "number"), ("IF-1", ("2026-11-01", "2026-11-30"), 10, "exact")])
def test_near_match_rule_with_service_dates(number, period, quantity, verdict):
    first = paper("IF-1", "2026-11-30", period=("2026-11-01", "2026-11-30"))
    assert checks.compare_invoices(*paper(number, "2026-12-05", quantity, period), *first) == verdict


def test_the_repeat_check_still_runs_when_the_match_fails(upload, approve):
    approve(upload(NOVEMBER))
    run = upload(ALTERED, lambda a: a["po_number"].update(value="PO-9999", printed_text="PO-9999"))
    assert run["results"]["match"]["status"] == "not_run" and codes(run) == ["duplicate", "po"]


def test_near_matches_are_checked_again_at_approval(upload, approve, reviewer):
    altered = upload(ALTERED)  # uploaded first, so nothing looks wrong yet
    november = upload(NOVEMBER)
    assert altered["state"] == "ready" and codes(november) == ["duplicate"]
    _, november = resolve(reviewer, november, "duplicate", reason="This is the real one")
    approve(november)
    refused = reviewer.post(f"/runs/{altered['id']}/decision", data={"decision": "approved", "name": "Sam", "number_confirmed": "yes"})
    assert refused.status_code == 409 and "very similar invoice has since been approved" in refused.text
    assert left_on("PO-1005") == 8


CALL = {"spoke_to": "Dana at Cedarline", "called_at": "2026-12-27T10:30"}


def test_a_different_account_is_held_and_never_updates_the_file(upload, approve, reviewer):
    run = upload("cedarline-CC-0885.pdf")
    v = run["problems"][0]["visual"]
    assert v["phone"] == "(555) 555-0135" and v["invoice_phone"] == "(555) 555-0199"
    page = reviewer.get(f"/runs/{run['id']}/decision").text
    assert "use (555) 555-0199, which is printed on the invoice" in page and "Approve invoice" not in page
    for incomplete in ({}, {"outcome": "confirmed"}, {"outcome": "confirmed", "spoke_to": "Dana"}, {**CALL, "outcome": "maybe"}):
        assert resolve(reviewer, run, "bank", **incomplete)[0].status_code == 409
    _, run = resolve(reviewer, run, "bank", **CALL, outcome="confirmed")
    assert run["state"] == "ready"
    run = approve(run)
    assert any("called (555) 555-0135 on 2026-12-27 at 10:30 and spoke to Dana at Cedarline" in e["text"] for e in run["events"])
    assert next(v for v in database.vendors() if v["vendor_id"] == "V-003")["bank_account_number"] == "1185530947"


def test_an_unconfirmed_call_is_recorded_but_does_not_unlock(upload, reviewer):
    run = upload("cedarline-CC-0885.pdf")
    _, run = resolve(reviewer, run, "bank", called_at=CALL["called_at"], outcome="no_answer")
    assert run["state"] == "needs_review" and len(run["calls"]) == 1
    _, run = resolve(reviewer, run, "bank", **CALL, outcome="denied")
    assert run["state"] == "needs_review"
    response, run = resolve(reviewer, run, "bank", **CALL, outcome="confirmed")  # a "no" can't be overridden by trying again
    assert response.status_code == 409 and run["state"] == "needs_review"


def test_one_or_two_digits_out_on_a_scan_may_be_a_misreading_but_is_still_held(upload, reviewer):
    run = upload(NOVEMBER, put("bank_account_number", "4400962311"))
    assert codes(run) == ["bank"] and "misread" in run["problems"][0]["title"] and run["problems"][0]["visual"]["close_ups"] == ["bank_account_number"]
    assert reviewer.get(f"/runs/{run['id']}/close-up/bank_account_number.jpg").content[:2] == b"\xff\xd8"
    far = upload(NOVEMBER, lambda a: (put("bank_account_number", "4411162311")(a), put("invoice_number", "IF-1")(a)))
    assert "misread" not in far["problems"][0]["title"]


def test_a_waiting_copy_is_mentioned_beside_the_approved_original(upload, approve):
    approve(upload(NOVEMBER))
    upload(ALTERED)
    run = upload(COPY)
    assert codes(run) == ["duplicate"] and "IF-3370, still waiting, looks like the same bill too" in run["problems"][0]["detail"]


def test_missing_bank_details_pass_with_a_note(upload):
    run = upload("harbor-paper-HP-20418.pdf", lambda a: [a[k].update(value=None, printed_text=None) for k in ("bank_name", "bank_routing_number", "bank_account_number")])
    assert run["state"] == "ready" and "account in our vendor file" in " ".join(run["results"]["bank"]["explained"])


# --- Every sample, in many orders

HAPPY = ["harbor-paper-HP-20418.pdf", "brightdesk-BD-2291.pdf", "cedarline-CC-0871.pdf", "ironbridge-IF-3307.pdf", "kestrel-KT-118264.pdf"]


def play(order, dice, monkeypatch, readings, pages):
    """Process everything in this order, as a reviewer who deals with each invoice in a random but sensible way."""
    database.reset()
    monkeypatch.setattr(pdf, "open_invoice", lambda data: pages[data])
    monkeypatch.setattr(reading, "read", lambda data, images, scan: readings[data])
    wrong = []
    for name in order:
        monkeypatch.setattr(checks.check_match, "__defaults__", (lambda a, b, n=name: wording_for(n),))
        run = finish(runs.create(name, name.encode()))
        want = CASES.get(name, {"state": "ready", "problems": []})
        if (run["state"], codes(run)) != (want["state"], want["problems"]):
            wrong.append((name, run["state"], codes(run)))
            continue
        problem = run["problems"][0] if run["problems"] else None
        if problem and problem["code"] in ("po", "charge", "bank") and dice.random() < 0.7:
            details = {"po": {"po": dice.choice(CASES[name].get("choices", ["-"]))}, "bank": {**CALL, "outcome": "confirmed"}}.get(problem["code"], {})
            decisions.resolve(run["id"], problem["key"], problem["action"], "Sam", "Agreed", details)
            run = runs.get(run["id"])
        if run["state"] == "ready":
            decisions.decide(run["id"], "approved", "Sam", "", True)
        elif dice.random() < 0.5:
            decisions.decide(run["id"], "rejected", "Sam", "Sent back", False)
    return wrong


def random_order(dice):
    """Any order that respects the stated requirements: an invoice that needs another approved first comes after it."""
    order = [*CASES, *HAPPY]
    dice.shuffle(order)
    for name, case in CASES.items():
        need = case["needs_approved"]
        if need and order.index(need) > order.index(name):
            order.remove(name)
            order.insert(dice.randint(order.index(need) + 1, len(order)), name)
    return order


def everything_loaded():
    pages, readings = {}, {}
    monkey = pytest.MonkeyPatch()
    for name in [*CASES, *HAPPY]:
        data = path_of(name).read_bytes()
        opened, is_scan = pdf.open_invoice(data)
        monkey.setattr(gemini, "read_invoice", lambda images, n=name: saved(n))
        readings[name.encode()] = reading.read(data, [p["image"] for p in opened], is_scan)
        pages[name.encode()] = ([{"width": 1, "height": 1, "image": b"x"}], is_scan)
    monkey.undo()
    return pages, readings


@pytest.mark.parametrize("seed", range(12))
def test_order_does_not_change_any_result(db, monkeypatch, seed):
    database.prepare()
    dice = random.Random(seed)
    pages, readings = LOADED or LOADED.extend(everything_loaded()) or LOADED
    order = random_order(dice)
    assert play(order, dice, monkeypatch, readings, pages) == [], order


LOADED = []


# --- Screens

def test_dashboard_separates_ready_from_held_and_never_approves(upload, approve, reviewer):
    approve(upload(NOVEMBER))
    upload("harbor-HP-20462.pdf"), upload(ALTERED), upload("harbor-HP-20431.pdf")
    upload("harbor-paper-HP-20418.pdf", lambda a: a["total"].update(value=None, printed_text=None))
    page = reviewer.get("/").text
    ready, held = page.split('id="held"')[0], page.split('id="held"')[1].split("Recent runs")[0]
    assert "$1,701.00" in ready and "$2,490.40" in ready  # 518.40 + 1,972.00, as printed
    assert "3 invoices, as printed. 1 may be a duplicate. 1 with no total" in " ".join(ready.split())
    assert ready.count(">Review and approve<") == 1 and held.count(">Resolve<") == 3
    assert held.index("IF-3370") < held.index("HP-20431") < held.index("HP-20418")  # most serious first
    assert "/decision" in held and 'value="approved"' not in page


def test_history_filters_use_a_colon(upload, reviewer):
    upload("harbor-HP-20462.pdf")
    page = reviewer.get("/history").text
    assert "All: 1" in page and "Ready to approve: 1" in page


def test_vendor_pages_add_up_before_tax(upload, approve, reviewer):
    approve(upload("brightdesk-BD-2291.pdf"))
    upload("brightdesk-BD-2318.pdf")
    v = next(v for v in database.vendors() if v["vendor_id"] == "V-002")
    assert (v["ordered"], v["billed"], v["left_to_bill"], v["open_orders"], v["waiting"], v["waiting_net"]) == (5530, 4060, 1470, 2, 1, 900)
    page = reviewer.get("/vendors/V-002").text
    for text in ("before tax", "PO-1007", "PO-1008", "BD-2318", "$1,470.00"):
        assert text in page
    assert "held until it" in reviewer.get("/vendors/V-006").text and reviewer.get("/vendors/V-999").status_code == 404


def test_an_unconfirmed_amount_is_not_counted_for_a_vendor(upload):
    upload("harbor-HP-20431.pdf")
    v = next(v for v in database.vendors() if v["vendor_id"] == "V-001")
    assert v["waiting"] == 1 and v["waiting_net"] is None and v["unconfirmed"] == 1


def test_gallery_lists_every_sample_and_shows_requirements(upload, approve, reviewer):
    page = reviewer.get("/process").text
    for name in [*CASES, *HAPPY]:
        assert f'value="{name}"' in page
    assert page.count("First approve BrightDesk BD-2291") == 2 and page.count("First approve Ironbridge Facilities IF-3307") == 2
    approve(upload("brightdesk-BD-2291.pdf"))
    assert reviewer.get("/process").text.count("BrightDesk BD-2291 is approved") == 2


def test_no_rule_names_a_sample():
    """Rules must be general: nothing in the app may mention a particular file, vendor, PO or invoice number."""
    text = " ".join(p.read_text() for p in (ROOT / "app").rglob("*") if p.suffix in (".py", ".html", ".js"))
    text = text.replace("PO-1007 opens that order", "").replace("/orders#PO-1007", "")
    names = [c["extracted"]["invoice_number"] for c in CASES.values() if c["extracted"]["invoice_number"]]
    names += [v["name"] for v in database.read_starting_data()["vendors"]] + [o["po_number"] for o in database.read_starting_data()["purchase_orders"]]
    assert [n for n in names if n in text] == []
