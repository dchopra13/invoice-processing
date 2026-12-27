"""All database access. The database holds live balances; the CSVs are only the starting point."""
import os
from pathlib import Path

import psycopg
from psycopg import sql
from psycopg.rows import dict_row

from .starting_data import (LINE_COLUMNS, PO_COLUMNS, VENDOR_COLUMNS, StartingDataError, data_version,  # noqa: F401
                            read_starting_data)

SCHEMA = (Path(__file__).parent / "schema.sql").read_text()
TABLES = {"vendors": VENDOR_COLUMNS, "purchase_orders": PO_COLUMNS, "po_lines": LINE_COLUMNS}
LOCK = 1007  # any fixed number; loads, resets and decisions happen one at a time


class SetupError(Exception):
    """The app has not been configured. The message is safe to show."""


def connect(autocommit=False):
    url = os.environ.get("DATABASE_URL", "").strip()
    if not url:
        raise SetupError("The database address (DATABASE_URL) has not been set.")
    # prepare_threshold=None is needed for Neon's pooled connections
    return psycopg.connect(url, row_factory=dict_row, connect_timeout=15, prepare_threshold=None,
                           autocommit=autocommit)


def prepare():
    """Create or upgrade the tables. Load the starting data if the database is empty or holds an older set.

    A newer starting set can't be merged into balances that invoices have already changed, so the demo is reset.
    """
    with connect() as conn:
        conn.execute("SELECT pg_advisory_xact_lock(%s)", [LOCK])
        conn.execute(SCHEMA)
        last = conn.execute("SELECT version FROM data_loads ORDER BY id DESC LIMIT 1").fetchone()
        if not last or last["version"] != data_version():
            _load(conn, "new starting data" if last else "first start")


def reset():
    """Put the starting data back and clear all invoices. Everything succeeds together or nothing changes."""
    with connect() as conn:
        conn.execute("SELECT pg_advisory_xact_lock(%s)", [LOCK])
        _load(conn, "reset")


def _load(conn, reason):
    data = read_starting_data()  # validated before anything is deleted
    conn.execute("""TRUNCATE resolutions, balance_changes, decisions, run_events, run_steps, run_pages, runs,
                             po_lines, purchase_orders, vendors""")
    for table, columns in TABLES.items():
        statement = sql.SQL("INSERT INTO {} ({}) VALUES ({})").format(
            sql.Identifier(table), sql.SQL(", ").join(map(sql.Identifier, columns)),
            sql.SQL(", ").join(map(sql.Placeholder, columns)))
        with conn.cursor() as cur:
            cur.executemany(statement, data[table])
        saved = conn.execute(sql.SQL("SELECT count(*) AS n FROM {}").format(sql.Identifier(table))).fetchone()["n"]
        if saved != len(data[table]):
            raise RuntimeError(f"{table}: expected {len(data[table])} rows, saved {saved}")
    conn.execute("INSERT INTO data_loads (reason, version) VALUES (%s, %s)", [reason, data_version()])


def purchase_orders():
    with connect() as conn:
        orders = conn.execute("""
            SELECT p.*, v.name AS vendor_name FROM purchase_orders p JOIN vendors v USING (vendor_id)
            ORDER BY po_number""").fetchall()
        lines = conn.execute("SELECT * FROM po_lines ORDER BY po_number, line_number").fetchall()
    for order in orders:
        order["lines"] = [line for line in lines if line["po_number"] == order["po_number"]]
        order["value_ordered"] = sum(line["quantity_ordered"] * line["unit_price"] for line in order["lines"])
        order["value_billed"] = sum(line["quantity_billed"] * line["unit_price"] for line in order["lines"])
        order["value_left"] = order["value_ordered"] - order["value_billed"]
        order["percent_billed"] = round(100 * order["value_billed"] / order["value_ordered"]) if order["value_ordered"] else 0
    return orders


def vendor(vendor_id):
    with connect() as conn:
        return conn.execute("SELECT * FROM vendors WHERE vendor_id = %s", [vendor_id]).fetchone() if vendor_id else None


def purchase_order(po_number):
    with connect() as conn:
        return conn.execute("SELECT * FROM purchase_orders WHERE po_number = %s", [po_number]).fetchone() if po_number else None


def last_loaded():
    with connect() as conn:
        return conn.execute("SELECT loaded_at FROM data_loads ORDER BY id DESC LIMIT 1").fetchone()["loaded_at"]


def vendors():
    """Each vendor with its order totals and waiting invoices, all before tax."""
    with connect() as conn:
        return conn.execute("""
            SELECT v.*, coalesce(o.open_orders, 0) AS open_orders, coalesce(o.ordered, 0) AS ordered, coalesce(o.billed, 0) AS billed,
                   coalesce(o.ordered - o.billed, 0) AS left_to_bill, coalesce(w.waiting, 0) AS waiting, w.waiting_net, coalesce(w.unconfirmed, 0) AS unconfirmed
            FROM vendors v
            LEFT JOIN (SELECT vendor_id, count(DISTINCT po_number) FILTER (WHERE status = 'open' AND quantity_billed < quantity_ordered) AS open_orders,
                              sum(quantity_ordered * unit_price) AS ordered, sum(quantity_billed * unit_price) AS billed
                       FROM purchase_orders JOIN po_lines USING (po_number) GROUP BY vendor_id) o USING (vendor_id)
            LEFT JOIN (SELECT vendor_id, count(*) AS waiting, sum(net) FILTER (WHERE NOT 'totals' = ANY(problems)) AS waiting_net,
                              count(*) FILTER (WHERE net IS NULL OR 'totals' = ANY(problems)) AS unconfirmed
                       FROM runs WHERE state IN ('ready', 'needs_review') GROUP BY vendor_id) w USING (vendor_id)
            ORDER BY v.vendor_id""").fetchall()
