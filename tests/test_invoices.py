"""Checks that each PDF, its answer key and the starting data all agree. These do not test the app's own reading."""
import json
from datetime import date
from decimal import Decimal as D
from pathlib import Path

import pytest
from pypdf import PdfReader

from app.starting_data import read_starting_data

ROOT = Path(__file__).resolve().parent.parent
KEYS = [json.loads(p.read_text()) for p in sorted((ROOT / "tests" / "answer_key").glob("*.json"))]
DATA = read_starting_data()


@pytest.fixture(params=KEYS, ids=lambda k: k["file"])
def key(request):
    return request.param


def test_there_are_two_invoices():
    assert len(KEYS) == 2


def test_pdf_shows_every_expected_value(key):
    text = " ".join(page.extract_text() for page in PdfReader(ROOT / "samples" / "invoices" / key["file"]).pages)
    x = key["extracted"]
    expected = [x["vendor_name"], x["vendor_tax_id"], x["invoice_number"], x["po_number"], *x["bank"].values()]
    expected += [f"${D(x[k]):,.2f}" for k in ("subtotal", "tax_amount", "total")]
    for line in x["lines"]:
        expected += [line["description"], f"${D(line['unit_price']):,.2f}", f"${D(line['line_total']):,.2f}"]
    for k in ("invoice_date", "due_date"):
        d = date.fromisoformat(x[k])
        assert f"{d:%m/%d/%Y}" in text or f"{d.day} {d:%B %Y}" in text
    assert [e for e in expected if e not in text] == []


def test_answer_key_maths(key):
    x = key["extracted"]
    for line in x["lines"]:
        assert D(line["quantity"]) * D(line["unit_price"]) == D(line["line_total"])
    assert sum(D(l["line_total"]) for l in x["lines"]) == D(x["subtotal"])
    assert D(x["subtotal"]) * D(x["tax_rate"]) == D(x["tax_amount"])
    assert D(x["subtotal"]) + D(x["tax_amount"]) == D(x["total"])


def test_answer_key_agrees_with_vendor_file_and_po(key):
    x = key["extracted"]
    vendor = next(v for v in DATA["vendors"] if v["vendor_id"] == key["vendor_id"])
    order = next(o for o in DATA["purchase_orders"] if o["po_number"] == key["matched_po"])
    assert vendor["tax_id"] == x["vendor_tax_id"]
    assert (vendor["bank_name"], vendor["bank_routing_number"], vendor["bank_account_number"]) == tuple(x["bank"].values())
    assert order["vendor_id"] == key["vendor_id"] and order["status"] == "open" and order["tax_rate"] == D(x["tax_rate"])
    left = {l["line_number"]: l["quantity_ordered"] - l["quantity_billed"] for l in DATA["po_lines"] if l["po_number"] == key["matched_po"]}
    price = {l["line_number"]: l["unit_price"] for l in DATA["po_lines"] if l["po_number"] == key["matched_po"]}
    for m in key["line_matches"]:
        line = x["lines"][m["invoice_line"] - 1]
        assert D(line["unit_price"]) == price[m["po_line"]]
        left[m["po_line"]] -= D(line["quantity"])
    after = key["po_after_approval"]
    assert left == {r["po_line"]: D(r["quantity"]) for r in after["remaining"]}
    assert sum(left[n] * price[n] for n in left) == D(after["remaining_value"])


def test_brightdesk_name_is_not_one_we_already_know():
    v = next(v for v in DATA["vendors"] if v["vendor_id"] == "V-002")
    assert "BrightDesk Office Supplies LLC" not in [v["name"], *v["alternative_names"]]


def test_app_never_refers_to_the_answer_key():
    for path in (ROOT / "app").rglob("*"):
        if path.suffix in (".py", ".html", ".sql", ".js"):
            text = path.read_text()
            assert "answer_key" not in text and "samples" not in text, path
