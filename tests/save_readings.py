"""Saves Gemini's real answers for the samples, so rule tests can be repeated without using the daily limit.

    python -m tests.save_readings [part of a file name]

Only tests use these files. The app always reads the PDF itself.
"""
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from app import gemini, pdf

ROOT = Path(__file__).resolve().parent.parent
FOLDER = ROOT / "tests" / "saved_readings"
SAMPLES = sorted([*(ROOT / "samples" / "invoices").glob("*.pdf"), *(ROOT / "samples" / "edge_cases").glob("*.pdf"), *(ROOT / "tests" / "extra").glob("*.pdf")])


def save(path):
    pages, _ = pdf.open_invoice(path.read_bytes())
    for _ in range(4):
        try:
            answer = gemini.read_invoice([p["image"] for p in pages])
            (FOLDER / f"{path.stem}.json").write_text(json.dumps(answer, indent=1, ensure_ascii=False) + "\n")
            return f"{path.name:36} saved, {gemini.model_used()}"
        except gemini.AIProblem as e:
            problem = str(e)
    return f"{path.name:36} FAILED {problem}"


if __name__ == "__main__":
    wanted = [p for p in SAMPLES if len(sys.argv) < 2 or sys.argv[1] in p.name]
    with ThreadPoolExecutor(4) as pool:
        print(*pool.map(save, wanted), sep="\n")
