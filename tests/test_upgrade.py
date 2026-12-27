"""Starting the new version on a database left by the version before the edge cases."""
from pathlib import Path

from app import database, main, runs

OLD_SCHEMA = (Path(__file__).parent / "upgrade" / "main_schema.sql").read_text()


def make_old_database():
    with database.connect() as conn:
        conn.execute("""DROP TABLE IF EXISTS resolutions, balance_changes, decisions, run_events, run_steps, run_pages, runs,
                        data_loads, po_lines, purchase_orders, vendors""")
        conn.execute(OLD_SCHEMA)
        conn.execute("""INSERT INTO vendors VALUES ('V-001', 'Harbor Paper Co', '{}', '00-4182736', 'approved', 'a@b.example', '1', 'Bank', '1', '2');
            INSERT INTO purchase_orders VALUES ('PO-1001', 'V-001', 'open', '2026-10-12', 'USD', 0.08, 'Priya', 'p@b.example');
            INSERT INTO po_lines VALUES ('PO-1001', 1, 'Copy paper', 'case', 20, 20, 20, 45, NULL);
            INSERT INTO runs (state, file_name, pdf, is_scan, reading) VALUES ('approved', 'old.pdf', 'x', false, '{"fields": {}, "lines": []}');
            INSERT INTO runs (state, file_name, pdf, is_scan) VALUES ('running', 'midway.pdf', 'x', false);
            INSERT INTO run_steps (run_id, position, key) VALUES (1, 1, 'read'), (1, 2, 'vendor'), (2, 1, 'read');
            INSERT INTO run_events (run_id, text) VALUES (1, 'Uploaded');
            INSERT INTO decisions (run_id, decision, name, reason, number_confirmed) VALUES (1, 'approved', 'Sam', '', false);
            INSERT INTO balance_changes VALUES (1, 'PO-1001', 1, 'Copy paper', 'case', 45, 20, 0);
            INSERT INTO data_loads (reason) VALUES ('first start');""")


def test_an_old_database_is_upgraded_once_and_works(process_on):
    make_old_database()
    database.prepare()
    assert runs.recent() == [] and len(database.purchase_orders()) >= 11  # old demo runs cleared, new starting data loaded
    run = process_on("harbor-paper-HP-20418.pdf")
    assert run["state"] == "ready"
    database.prepare()  # a restart must not reset again
    assert len(runs.recent()) == 1


def test_a_failed_upgrade_leaves_the_old_data_alone(monkeypatch):
    make_old_database()

    def broken():
        raise database.StartingDataError(["vendors.csv row 2: tax_id is missing"])
    monkeypatch.setattr(database, "read_starting_data", broken)
    main._ready = False
    try:
        database.prepare()
        raise AssertionError("The upgrade should have failed")
    except database.StartingDataError:
        pass
    with database.connect() as conn:
        assert conn.execute("SELECT count(*) AS n FROM runs").fetchone()["n"] == 2
        assert conn.execute("SELECT quantity_billed AS q FROM po_lines").fetchone()["q"] == 20
