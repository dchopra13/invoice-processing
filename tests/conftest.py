import os
import time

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
os.environ["GEMINI_API_KEY"] = "not-a-real-key"
os.environ["GEMINI_URL"] = "http://127.0.0.1:1/tests-must-not-call-gemini"

from fastapi.testclient import TestClient  # noqa: E402

from app import database, gemini, main, runs  # noqa: E402

from . import helpers  # noqa: E402


@pytest.fixture
def db():
    """A database with no tables, as on the very first start."""
    with database.connect() as conn:
        conn.execute("""DROP TABLE IF EXISTS resolutions, balance_changes, decisions, run_events, run_steps, run_pages, runs,
                        data_loads, po_lines, purchase_orders, vendors""")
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


def fake_ai(monkeypatch, name, answer=None, wording=helpers.BRIGHTDESK_WORDING):
    def read(images):
        if isinstance(answer, Exception):
            raise answer
        return answer or helpers.ai_answer(name)

    def match(invoice_items, po_items):
        if isinstance(wording, Exception):
            raise wording
        return wording
    monkeypatch.setattr(gemini, "read_invoice", read)
    monkeypatch.setattr(gemini, "match_wording", match)
    monkeypatch.setattr(runs.checks.check_match, "__defaults__", (match,))


@pytest.fixture
def process_on(monkeypatch):
    """Like process, but straight into whatever database is there."""
    def go(name):
        fake_ai(monkeypatch, name)
        return finish(runs.create(name, helpers.pdf_bytes(name)))
    return go


@pytest.fixture
def process(reviewer, monkeypatch):
    """Upload an invoice, wait for it to finish, and return the run. Gemini's answers are faked; everything else is real."""
    def go(name, answer=None, wording=helpers.BRIGHTDESK_WORDING, upload_as="document.pdf"):
        fake_ai(monkeypatch, name, answer, wording)
        response = reviewer.post("/process", files={"file": (upload_as, helpers.pdf_bytes(name), "application/pdf")}, follow_redirects=False)
        return finish(int(response.headers["location"].split("/")[-1]))
    return go


def finish(run_id):
    for _ in range(200):
        run = runs.get(run_id)
        if run["state"] != "running":
            return run
        time.sleep(0.02)
    raise AssertionError("The run did not finish")
