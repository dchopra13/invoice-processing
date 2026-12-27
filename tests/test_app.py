import psycopg
import pytest

from app import database, main
from app.starting_data import StartingDataError

from .conftest import CODE


def set_billed(quantity):
    with database.connect() as conn:
        conn.execute("UPDATE po_lines SET quantity_billed = %s WHERE po_number = 'PO-1007' AND line_number = 1", [quantity])


def left_on(po):
    return next(o for o in database.purchase_orders() if o["po_number"] == po)["value_left"]


def test_first_start_loads_all_data(db):
    db.prepare()
    orders = db.purchase_orders()
    assert len(db.vendors()) == 6 and len(orders) == 15
    assert sum(len(o["lines"]) for o in orders) == 32
    assert left_on("PO-1007") == 3500 and left_on("PO-1003") == 0


def test_a_restart_keeps_live_balances(db):
    db.prepare()
    set_billed(6)
    db.prepare()
    assert left_on("PO-1007") == 2600


def test_a_failed_reset_changes_nothing(db, monkeypatch):
    db.prepare()
    set_billed(6)

    def bad():
        raise StartingDataError(["vendors.csv row 3: tax_id is missing"])
    monkeypatch.setattr(database, "read_starting_data", bad)
    with pytest.raises(StartingDataError):
        db.reset()
    assert left_on("PO-1007") == 2600


def test_database_refuses_billing_more_than_ordered(db):
    db.prepare()
    with pytest.raises(psycopg.errors.CheckViolation):
        set_billed(11)


def test_order_and_vendor_pages(reviewer):
    set_billed(6)
    page = reviewer.get("/orders").text
    for expected in ("PO-1007", "PO-1011", "$3,500.00", "$2,600.00", "26%"):
        assert expected in page
    page = reviewer.get("/vendors").text
    assert "BrightDesk Supplies" in page and "Ending 6618" in page and "7302946618" not in page


def test_empty_screens_say_what_to_do(reviewer):
    assert "Process your first invoice" in reviewer.get("/").text
    assert "No invoices yet" in reviewer.get("/history").text
    assert "find that page" in reviewer.get("/runs/999").text


def test_reset_restores_balances_and_needs_confirmation(reviewer):
    set_billed(6)
    assert reviewer.post("/reset").status_code == 400
    assert left_on("PO-1007") == 2600
    page = reviewer.post("/reset", data={"confirm": "yes"})
    assert "The demo has been reset" in page.text
    assert left_on("PO-1007") == 3500


def test_link_lets_reviewer_in_and_removes_code_from_address(visitor):
    first = visitor.get(f"/?code={CODE}", follow_redirects=False)
    assert first.status_code == 303 and first.headers["location"] == "/"
    assert "HttpOnly" in first.headers["set-cookie"] and CODE not in first.headers["set-cookie"]
    assert visitor.get("/").status_code == 200


def test_no_entry_without_the_right_code(visitor):
    assert visitor.get("/").status_code == 403
    assert visitor.get("/?code=wrong-code-12345").status_code == 403
    assert visitor.post("/reset", data={"confirm": "yes"}).status_code == 403


def test_changing_the_code_locks_out_old_links(reviewer, monkeypatch):
    monkeypatch.setenv("ACCESS_CODE", "a-brand-new-code-456")
    assert reviewer.get("/").status_code == 403


@pytest.mark.parametrize("code", ["", "short", "has spaces in the code"])
def test_nobody_gets_in_if_the_code_is_not_set_properly(reviewer, monkeypatch, code):
    monkeypatch.setenv("ACCESS_CODE", code)
    page = reviewer.get("/")
    assert page.status_code == 503 and "Setup isn" in page.text


def test_database_problems_show_an_error_without_leaking_the_address(reviewer, monkeypatch):
    monkeypatch.setattr(main, "_ready", False)
    monkeypatch.setenv("DATABASE_URL", "postgresql://secretuser:secretpass@127.0.0.1:1/none")
    page = reviewer.get("/")
    assert page.status_code == 503 and "database isn" in page.text and "secret" not in page.text
    monkeypatch.setenv("DATABASE_URL", "")
    page = reviewer.get("/")
    assert page.status_code == 503 and "DATABASE_URL" in page.text


def test_health_check_needs_no_code(visitor):
    assert visitor.get("/healthz").text == "ok"


def test_opening_reset_as_a_page_asks_first_and_changes_nothing(reviewer):
    """A sleeping server can turn the button press into a page visit."""
    set_billed(6)
    page = reviewer.get("/reset")
    assert page.status_code == 200 and "Reset the demo?" in page.text and "Clear and reset" in page.text
    assert left_on("PO-1007") == 2600


@pytest.mark.parametrize("method, path", [("GET", "/runs/abc"), ("GET", "/nowhere"), ("GET", "/runs/1/retry"), ("PUT", "/orders"), ("POST", "/orders")])
def test_no_address_ever_shows_raw_code(reviewer, method, path):
    page = reviewer.request(method, path)
    assert page.status_code in (404, 405) and "<h1>" in page.text and "detail" not in page.text.split("<main>")[1].split("</main>")[0]
