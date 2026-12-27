"""Protects the happy path. Runs the five original samples through the whole app with real Gemini readings.

    python -m tests.happy_path record    save the results as the baseline (done once, before the edge cases)
    python -m tests.happy_path compare   run them again and list every difference from the baseline

Uses DATABASE_URL, which must be on this machine, because it resets the data. Costs about 18 Gemini requests.
"""
import json
import sys
import time
from pathlib import Path

from psycopg.conninfo import conninfo_to_dict

from app import database, decisions, gemini, runs

ROOT = Path(__file__).resolve().parent.parent
BASELINE = ROOT / "tests" / "happy_path_baseline.json"
FILES = ["harbor-paper-HP-20418.pdf", "brightdesk-BD-2291.pdf", "cedarline-CC-0871.pdf", "ironbridge-IF-3307.pdf", "kestrel-KT-118264.pdf"]
TIMES = 3


def snapshot(run):
    """What a reviewer would see, in a form that can be compared. AI-written reasons vary, so they are left out."""
    read = run["reading"]
    steps = {}
    for step in run["steps"]:
        r = step["result"] or {}
        rows = [[x["label"], x["invoice"], x["record"], x["result"]] for x in r.get("rows", [])]
        steps[step["key"]] = {"status": step["status"], "finding": r.get("finding"), "rows": rows}
    explained = [text.split(". ")[0] for s in run["steps"] for text in (s["result"] or {}).get("explained", [])]
    return {"state": run["state"], "summary": run["summary"], "po": run["po_number"], "matches": run["matches"],
            "fields": {k: v["value"] for k, v in read["fields"].items()} if read else None,
            "lines": [{k: v["value"] for k, v in line.items()} for line in read["lines"]] if read else None,
            "steps": steps, "explained": explained}


def process(name):
    started = time.time()
    run_id = runs.create("document.pdf", (ROOT / "samples" / "invoices" / name).read_bytes())
    outages = 0
    while (run := runs.get(run_id))["state"] in ("running", "error"):
        if run["state"] == "error":  # Gemini unavailable: press Retry, as a person would
            outages += 1
            if outages > 8:
                break
            time.sleep(8)
            runs.retry(run_id)
        time.sleep(0.1)
    result = snapshot(run)
    if run["state"] == "ready":
        decisions.decide(run_id, "approved", "Baseline", "", True)
        result["confirmed"] = decisions.confirm_saved(run_id)
        result["balance"] = [[c["description"], str(c["left_before"]), str(c["left_after"])] for c in runs.get(run_id)["changes"]]
    print(f"  {name:30} {run['state']:13} {time.time() - started:5.1f}s  outages: {outages}", flush=True)
    return result


def run_all():
    import os
    if conninfo_to_dict(os.environ["DATABASE_URL"]).get("host") not in ("localhost", "127.0.0.1"):
        sys.exit("DATABASE_URL must be on this machine: this resets the data.")
    database.prepare()
    rounds = []
    for n in range(TIMES):
        print("Round", n + 1)
        database.reset()
        rounds.append({name: process(name) for name in FILES})
    return rounds


def differences(old, new, path=""):
    if isinstance(old, dict) and isinstance(new, dict):
        for k in [*old, *(k for k in new if k not in old)]:
            here = f"{path}/{k}"
            if k not in new:
                yield f"{here}: gone"
            elif k not in old:
                yield f"{here}: NEW {json.dumps(new[k])[:110]}"
            else:
                yield from differences(old[k], new[k], here)
    elif old != new:
        yield f"{path}: {json.dumps(old)[:150]}  ->  {json.dumps(new)[:150]}"


if __name__ == "__main__":
    rounds = run_all()
    if sys.argv[1:] == ["record"]:
        BASELINE.write_text(json.dumps(rounds, indent=1) + "\n")
    else:
        base = json.loads(BASELINE.read_text())
        for name in FILES:
            print(f"\n{name}")
            seen = [d for r in rounds for d in differences(base[0][name], r[name])]
            for d in dict.fromkeys(seen):
                print(f"  [{seen.count(d)}/{TIMES}] {d}")
    good = sum(r[name]["state"] == "ready" and r[name].get("confirmed") for r in rounds for name in FILES)
    print(f"\n{good} of {TIMES * len(FILES)} recommended for approval, approved and confirmed")
