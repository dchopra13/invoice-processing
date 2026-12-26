"""Reads the sample invoices with the real Gemini and compares every value with the answer key.

This uses the free daily allowance, so it is run by hand, not with the other tests:
    python -m tests.live_check [times]
"""
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal, InvalidOperation

from app import gemini, pdf, reading

from .helpers import KEYS, expected_fields, pdf_bytes


def same(expected, got):
    try:
        return Decimal(expected) == Decimal(got)
    except (InvalidOperation, TypeError):
        return expected == got


def check(name):
    data, started = pdf_bytes(name), time.time()
    pages, is_scan = pdf.open_invoice(data)
    try:
        found = reading.read(data, [p["image"] for p in pages], is_scan)
    except gemini.AIProblem as e:
        return name, time.time() - started, [str(e)]
    wrong = [f"{k}: expected {v}, got {found['fields'][k]['value']}" for k, v in expected_fields(name).items() if not same(v, found["fields"][k]["value"])]
    lines = KEYS[name]["extracted"]["lines"]
    if len(lines) != len(found["lines"]):
        wrong.append(f"expected {len(lines)} lines, got {len(found['lines'])}")
    for i, (a, b) in enumerate(zip(lines, found["lines"]), 1):
        wrong += [f"line {i} {k}: expected {v}, got {b[k]['value']}" for k, v in a.items() if not same(v, b[k]["value"])]
    return name, time.time() - started, wrong


if __name__ == "__main__":
    jobs = list(KEYS) * int(sys.argv[1] if len(sys.argv) > 1 else 1)
    with ThreadPoolExecutor(3) as pool:
        results = list(pool.map(check, jobs))
    for name, seconds, wrong in results:
        print(f"{name:32} {seconds:5.1f}s  {'every value correct' if not wrong else wrong}")
    print(f"{sum(not w for _, _, w in results)} of {len(results)} readings fully correct")
