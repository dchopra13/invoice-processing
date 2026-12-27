"""Test helpers. Fake AI answers are built from the answer key, so app logic can be tested without using Gemini."""
import copy
import json
from pathlib import Path

from app import gemini

ROOT = Path(__file__).resolve().parent.parent
KEYS = {k["file"]: k for k in (json.loads(p.read_text()) for p in sorted((ROOT / "tests" / "answer_key").glob("*.json")))}
HARBOR, BRIGHTDESK, CEDARLINE = "harbor-paper-HP-20418.pdf", "brightdesk-BD-2291.pdf", "cedarline-CC-0871.pdf"
IRONBRIDGE, KESTREL = "ironbridge-IF-3307.pdf", "kestrel-KT-118264.pdf"
BRIGHTDESK_WORDING = {1: (1, "Both are black office chairs."), 2: (2, "Both are desks of the same width.")}


def pdf_bytes(name):
    return (ROOT / "samples" / "invoices" / name).read_bytes()


def expected_fields(name):
    x = KEYS[name]["extracted"]
    fields = {k: x.get(k) for k in gemini.FIELDS if k not in ("vendor_phone", "document_title") or k in x}
    fields.update(tax_rate="8", prices_include_tax="yes" if x.get("prices_include_tax") else None, bank_name=x["bank"]["bank_name"],
                  bank_routing_number=x["bank"]["routing_number"], bank_account_number=x["bank"]["account_number"])
    return fields


def ai_answer(name, **changes):
    """What Gemini would say if it read the invoice perfectly, with any changes a test needs."""
    def item(key, value):
        printed = value
        if value is not None and key in ("subtotal", "tax_amount", "total", "unit_price", "line_total"):
            printed = f"${float(value):,.2f}"
        elif key == "currency":
            printed = "$"
        elif key == "prices_include_tax" and value:
            printed = "All prices include sales tax."
        return {"value": value, "printed_text": printed, "page": 1 if value else None, "box": [100, 100, 120, 200] if value else None}
    fields = {**expected_fields(name), **changes}
    lines = [{k: item(k, line.get(k)) for k in gemini.LINE_FIELDS} for line in copy.deepcopy(fields.pop("lines", KEYS[name]["extracted"]["lines"]))]
    return {**{k: item(k, v) for k, v in fields.items()}, "lines": lines}
