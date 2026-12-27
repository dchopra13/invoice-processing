"""The five original samples must keep giving the results recorded before the edge cases were built (happy_path_baseline.json)."""
import json

import pytest

from app import database, decisions, runs

from .conftest import fake_ai, finish
from .happy_path import BASELINE, FILES, snapshot
from .test_edge_cases import path_of, saved, wording_for

BEFORE = json.loads(BASELINE.read_text())[0]


def test_the_baseline_was_fifteen_out_of_fifteen():
    rounds = json.loads(BASELINE.read_text())
    assert len(rounds) == 3 and all(r[f]["state"] == "ready" and r[f]["confirmed"] for r in rounds for f in FILES)


@pytest.mark.parametrize("name", FILES)
def test_same_result_as_before(db, monkeypatch, name):
    database.prepare()
    fake_ai(monkeypatch, name, saved(name), wording_for(name))
    run = finish(runs.create("document.pdf", path_of(name).read_bytes()))
    now, before = snapshot(run), BEFORE[name]
    for key in ("state", "po", "matches", "explained"):
        assert now[key] == before[key], key
    assert {k: now["fields"][k] for k in before["fields"]} == before["fields"] and now["lines"] == before["lines"]
    for key, step in before["steps"].items():
        if key == "recommend":
            continue  # it now counts the new checks too
        assert (now["steps"][key]["status"], now["steps"][key]["finding"]) == (step["status"], step["finding"]), key
        assert [r for r in step["rows"] if r not in now["steps"][key]["rows"]] == [], key  # nothing lost; new rows are allowed
    assert all(s["status"] == "passed" for s in now["steps"].values())
    decisions.decide(run["id"], "approved", "Test", "", True)
    assert decisions.confirm_saved(run["id"])
    assert [[c["description"], str(c["left_before"]), str(c["left_after"])] for c in runs.get(run["id"])["changes"]] == before["balance"]
