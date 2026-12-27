import shutil
from datetime import date
from decimal import Decimal

import pytest

from app.starting_data import DATA_DIR, StartingDataError, read_starting_data

DATA = read_starting_data()
LINES = {}
for line in DATA["po_lines"]:
    LINES.setdefault(line["po_number"], []).append(line)
ORDERS = {o["po_number"]: o for o in DATA["purchase_orders"]}


def value(po):
    return sum(l["quantity_ordered"] * l["unit_price"] for l in LINES[po])


def test_agreed_vendors_and_po_values():
    assert len(DATA["vendors"]) == 6
    assert {po: value(po) for po in ORDERS} == {
        "PO-1001": 1080, "PO-1002": 2700, "PO-1003": 1160, "PO-1004": 1000, "PO-1005": 2040, "PO-1006": 10895,
        "PO-1007": 3500, "PO-1008": 870, "PO-1009": 1200, "PO-1010": 2700, "PO-1011": 1350,
        "PO-1012": 900, "PO-1013": Decimal("194.55"), "PO-1014": 950, "PO-1015": 420}


def test_po_1007_is_the_agreed_happy_path_order():
    assert [(l["quantity_ordered"], l["unit_price"], l["quantity_received"], l["quantity_billed"]) for l in LINES["PO-1007"]] == [
        (10, 150, 10, 0), (5, 400, 5, 0)]


def test_po_1006_has_twelve_lines():
    assert [l["line_number"] for l in LINES["PO-1006"]] == list(range(1, 13))


def test_harbor_has_two_open_orders_an_invoice_could_fit():
    a, b = LINES["PO-1002"], LINES["PO-1011"]
    assert len(a) == len(b) == 1
    assert a[0]["description"] == b[0]["description"] and a[0]["unit_price"] == b[0]["unit_price"] == 45
    assert (a[0]["quantity_ordered"], b[0]["quantity_ordered"]) == (60, 30)
    for po in ("PO-1002", "PO-1011"):
        assert ORDERS[po]["status"] == "open" and ORDERS[po]["vendor_id"] == "V-001"


def test_po_1005_is_three_months_of_four_visits():
    visits = LINES["PO-1005"][0]
    assert visits["quantity_per_month"] == 4 and visits["quantity_ordered"] == 12
    assert (ORDERS["PO-1005"]["service_start"], ORDERS["PO-1005"]["service_end"]) == (date(2026, 11, 1), date(2027, 1, 31))
    november = 4 * visits["unit_price"]
    tax = november * ORDERS["PO-1005"]["tax_rate"]
    assert (november, tax, november + tax) == (480, Decimal("38.40"), Decimal("518.40"))


def test_po_1009_is_open_and_unbilled():
    assert ORDERS["PO-1009"]["status"] == "open"
    assert all(l["quantity_billed"] == 0 for l in LINES["PO-1009"])


def test_identities_cannot_belong_to_real_companies():
    for v in DATA["vendors"]:
        assert v["tax_id"].startswith("00-")  # never issued
        assert " 555-01" in v["phone"]  # reserved for fiction
        assert v["email"].endswith(".example")  # reserved domain
        digits = [int(d) for d in v["bank_routing_number"]]
        assert sum(d * w for d, w in zip(digits, [3, 7, 1] * 3)) % 10 != 0  # fails the real routing number test


@pytest.mark.parametrize("file, old, new, expected", [
    ("vendors.csv", "V-002,", "V-001,", "vendors.csv row 3: vendor_id V-001 appears more than once"),
    ("vendors.csv", "00-7319054", "", "vendors.csv row 3: tax_id is missing"),
    ("purchase_orders.csv", "PO-1007,V-002", "PO-1007,V-999", "purchase_orders.csv row 8: vendor V-999 is not in vendors.csv"),
    ("purchase_orders.csv", "2026-10-12", "12/10/26", "purchase_orders.csv row 2: order_date must be a date"),
    ("purchase_orders.csv", "PO-1001,V-001,open,2026-10-12,USD,0.08", "PO-1001,V-001,open,2026-10-12,USD,8", "tax_rate must be a fraction"),
    ("po_lines.csv", "each,10,10,0,150.00", "each,ten,10,0,150.00", "po_lines.csv row 21: quantity_ordered must be a number"),
    ("po_lines.csv", "each,10,10,0,150.00", "each,NaN,10,0,150.00", "quantity_ordered must be a number"),
    ("po_lines.csv", "each,10,10,0,150.00", "each,10,10,11,150.00", "quantity_billed is more than quantity_ordered"),
    ("po_lines.csv", "PO-1009,", "PO-1999,", "PO PO-1009 has no lines"),
    ("po_lines.csv", "each,10,10,0,150.00,", "each,10,10,0", "has the wrong number of values"),
    ("po_lines.csv", "unit_price", "price", "columns must be exactly"),
])
def test_a_bad_row_rejects_everything_and_is_named(tmp_path, file, old, new, expected):
    folder = shutil.copytree(DATA_DIR, tmp_path / "data")
    text = (folder / file).read_text()
    assert old in text
    (folder / file).write_text(text.replace(old, new, 1))
    with pytest.raises(StartingDataError) as e:
        read_starting_data(folder)
    assert expected in str(e.value)
