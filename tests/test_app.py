import psycopg
import pytest

from app import database, main
from app.starting_data import StartingDataError

from .conftest import CODE


def set_billed(quantity):
    with database.connect() as conn:
        conn.execute("UPDATE po_lines SET quantity_billed = %s WHERE po_number = 'PO-1007' AND line_number = 1", [quantity])


def left_on(po):
    return next(o for o in database.overview()["orders"] if o["po_number"] == po)["value_left"]


def test_first_start_loads_all_data(db):
    db.prepare()
    data = db.overview()
    assert len(data["vendors"]) == 5 and len(data["orders"]) == 11
    assert sum(len(o["lines"]) for o in data["orders"]) == 26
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


def test_page_shows_pos_and_hides_full_bank_numbers(reviewer):
    page = reviewer.get("/").text
    for expected in ("PO-1007", "PO-1011", "$3,500.00", "$10,895.00", "BrightDesk Supplies", "ending 6618"):
        assert expected in page
    assert "7302946618" not in page


def test_reset_restores_balances_and_needs_confirmation(reviewer):
    set_billed(6)
    assert reviewer.post("/reset").status_code == 400
    assert left_on("PO-1007") == 2600
    page = reviewer.post("/reset", data={"confirm": "yes"})
    assert "starting data has been restored" in page.text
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
