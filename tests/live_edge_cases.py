"""Runs every edge-case sample through the app with real Gemini readings and compares with the expected results.

    python -m tests.live_edge_cases      uses DATABASE_URL, which must be on this machine, because it resets the data

Costs about 24 requests.
"""
import json
import os
import sys
import time
from pathlib import Path

from psycopg.conninfo import conninfo_to_dict

from app import database, decisions, runs

ROOT = Path(__file__).resolve().parent.parent
CASES = json.loads((ROOT / "tests" / "edge_cases.json").read_text())


def process(path):
    run_id, tries = runs.create("document.pdf", path.read_bytes()), 0
    while (run := runs.get(run_id))["state"] in ("running", "error"):
        if run["state"] == "error":
            tries += 1
            if tries > 6:
                break
            time.sleep(6)
            runs.retry(run_id)
        time.sleep(0.1)
    return run


if __name__ == "__main__":
    if conninfo_to_dict(os.environ["DATABASE_URL"]).get("host") not in ("localhost", "127.0.0.1"):
        sys.exit("DATABASE_URL must be on this machine: this resets the data.")
    database.prepare()
    database.reset()
    for needed in dict.fromkeys(c["needs_approved"] for c in CASES if c["needs_approved"]):
        decisions.decide(process(ROOT / "samples" / "invoices" / needed)["id"], "approved", "Live check", "", True)
    good = 0
    for case in CASES:
        run = process(ROOT / "samples" / "edge_cases" / case["file"])
        found = [p["code"] for p in run["problems"]]
        ok = (run["state"], found) == (case["state"], case["problems"])
        good += ok
        print(f"{'ok  ' if ok else 'DIFF'} {case['file']:32} {run['state']:13} {', '.join(found):14} {run['model']}", flush=True)
    print(f"{good} of {len(CASES)} as expected")
