import os

import pytest
from psycopg.conninfo import conninfo_to_dict

CODE = "test-access-code-123"
TEST_URL = os.environ.get("TEST_DATABASE_URL", "")

# These tests wipe the database they use, so they only ever run against one on this machine.
if not TEST_URL:
    raise pytest.UsageError("Set TEST_DATABASE_URL to an empty Postgres database on this machine.")
if conninfo_to_dict(TEST_URL).get("host") not in ("localhost", "127.0.0.1"):
    raise pytest.UsageError("TEST_DATABASE_URL must point to localhost. The tests wipe the database.")
os.environ["DATABASE_URL"] = TEST_URL
os.environ["ACCESS_CODE"] = CODE

from fastapi.testclient import TestClient  # noqa: E402

from app import database, main  # noqa: E402


@pytest.fixture
def db():
    """A database with no tables, as on the very first start."""
    with database.connect() as conn:
        conn.execute("DROP TABLE IF EXISTS data_loads, po_lines, purchase_orders, vendors")
    main._ready = False
    return database


@pytest.fixture
def visitor(db):
    """Someone without the access link."""
    with TestClient(main.app, raise_server_exceptions=False) as client:
        yield client


@pytest.fixture
def reviewer(visitor):
    """Someone who opened the access link."""
    assert visitor.get(f"/?code={CODE}").status_code == 200
    return visitor
