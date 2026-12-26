"""All database access. The database holds live balances; the CSVs are only the starting point."""
import os
from pathlib import Path

import psycopg
from psycopg import sql
from psycopg.rows import dict_row

from .starting_data import LINE_COLUMNS, PO_COLUMNS, VENDOR_COLUMNS, read_starting_data

SCHEMA = (Path(__file__).parent / "schema.sql").read_text()
TABLES = {"vendors": VENDOR_COLUMNS, "purchase_orders": PO_COLUMNS, "po_lines": LINE_COLUMNS}
LOAD_LOCK = 1007  # any fixed number; stops two loads running at once


class SetupError(Exception):
    """The app has not been configured. The message is safe to show."""


def connect():
    url = os.environ.get("DATABASE_URL", "").strip()
    if not url:
        raise SetupError("The database address (DATABASE_URL) has not been set.")
    # prepare_threshold=None is needed for Neon's pooled connections
    return psycopg.connect(url, row_factory=dict_row, connect_timeout=15, prepare_threshold=None)


def prepare():
    """Create the tables and, only if the database is empty, load the starting data."""
    with connect() as conn:
        conn.execute("SELECT pg_advisory_xact_lock(%s)", [LOAD_LOCK])
        conn.execute(SCHEMA)
        if not conn.execute("SELECT 1 FROM data_loads LIMIT 1").fetchone():
            _load(conn, "first start")


def reset():
    """Put the starting data back. Everything succeeds together or nothing changes."""
    with connect() as conn:
        conn.execute("SELECT pg_advisory_xact_lock(%s)", [LOAD_LOCK])
        _load(conn, "reset")


def _load(conn, reason):
    data = read_starting_data()  # validated before anything is deleted
    conn.execute("TRUNCATE po_lines, purchase_orders, vendors")
    for table, columns in TABLES.items():
        statement = sql.SQL("INSERT INTO {} ({}) VALUES ({})").format(
            sql.Identifier(table), sql.SQL(", ").join(map(sql.Identifier, columns)),
            sql.SQL(", ").join(map(sql.Placeholder, columns)))
        with conn.cursor() as cur:
            cur.executemany(statement, data[table])
        saved = conn.execute(sql.SQL("SELECT count(*) AS n FROM {}").format(sql.Identifier(table))).fetchone()["n"]
        if saved != len(data[table]):
            raise RuntimeError(f"{table}: expected {len(data[table])} rows, saved {saved}")
    conn.execute("INSERT INTO data_loads (reason) VALUES (%s)", [reason])


def overview():
    """Vendors, POs with their balances, and when the data was last loaded."""
    with connect() as conn:
        vendors = conn.execute("SELECT * FROM vendors ORDER BY vendor_id").fetchall()
        orders = conn.execute("""
            SELECT p.*, v.name AS vendor_name FROM purchase_orders p JOIN vendors v USING (vendor_id)
            ORDER BY po_number""").fetchall()
        lines = conn.execute("""
            SELECT *, quantity_ordered - quantity_billed AS quantity_left,
                   quantity_ordered * unit_price AS value_ordered,
                   (quantity_ordered - quantity_billed) * unit_price AS value_left
            FROM po_lines ORDER BY po_number, line_number""").fetchall()
        loaded = conn.execute("SELECT loaded_at, reason FROM data_loads ORDER BY id DESC LIMIT 1").fetchone()
    for order in orders:
        order["lines"] = [line for line in lines if line["po_number"] == order["po_number"]]
        order["value_ordered"] = sum(line["value_ordered"] for line in order["lines"])
        order["value_left"] = sum(line["value_left"] for line in order["lines"])
    return {"vendors": vendors, "orders": orders, "loaded": loaded}
