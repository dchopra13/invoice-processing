"""Turns the AI's answer into values we can trust. Anything missing or inconsistent is left blank and flagged."""
import re
from datetime import date
from decimal import Decimal

from . import gemini, pdf

LABELS = {
    "vendor_name": "Vendor name", "vendor_tax_id": "Vendor tax ID", "vendor_phone": "Vendor phone",
    "document_title": "Document title", "billed_to": "Billed to", "invoice_number": "Invoice number",
    "invoice_date": "Invoice date", "due_date": "Due date", "po_number": "PO number", "currency": "Currency",
    "service_start": "Service period starts", "service_end": "Service period ends", "subtotal": "Subtotal",
    "tax_rate": "Tax rate", "tax_amount": "Tax", "total": "Total due", "prices_include_tax": "Prices include tax",
    "bank_name": "Bank", "bank_routing_number": "Bank routing number", "bank_account_number": "Bank account",
    "description": "Description", "quantity": "Quantity", "unit": "Unit", "unit_price": "Price", "line_total": "Line total",
}
NUMBERS = {"subtotal", "tax_rate", "tax_amount", "total", "quantity", "unit_price", "line_total"}
DIGITS = {"vendor_phone", "vendor_tax_id", "bank_routing_number", "bank_account_number"}
DATES = {"invoice_date", "due_date", "service_start", "service_end"}
REQUIRED = ["vendor_name", "invoice_number", "invoice_date", "currency", "tax_amount", "total"]
REQUIRED_ON_LINES = ["description", "quantity", "unit_price", "line_total"]
# If the PDF has text, these must also be found in it
CONFIRM = ["vendor_name", "vendor_tax_id", "invoice_number", "po_number", "total"]


def read(pdf_bytes, page_images, is_scan):
    answer = gemini.read_invoice(page_images)
    fields = {k: _clean(k, answer.get(k), len(page_images)) for k in gemini.FIELDS}
    raw_lines = answer.get("lines")
    if not isinstance(raw_lines, list):
        raise gemini.AIProblem("Gemini's answer was incomplete, so we didn't use it.")
    lines = [{k: _clean(k, line.get(k), len(page_images)) for k in gemini.LINE_FIELDS}
             for line in raw_lines if isinstance(line, dict)]
    if not is_scan:
        everything = [*fields.values(), *(value for line in lines for value in line.values())]
        pdf.locate(pdf_bytes, [value for value in everything if value["printed"]])
        for value in everything:  # the AI copied it correctly but converted it wrongly, so code converts it
            by_code, note = value.pop("reconvert", (None, ""))
            if by_code and value["confirmed"]:
                value.update(value=by_code, note=note)
        for key in CONFIRM:
            if fields[key]["value"] is not None and not fields[key].get("confirmed"):
                _blank(fields[key], "The AI's reading isn't in the PDF's own text")
    for value in [*fields.values(), *(v for line in lines for v in line.values())]:
        value.pop("reconvert", None)
    kind = answer.get("document_type")
    return {"fields": fields, "lines": lines, "document_type": kind if kind in gemini.DOCUMENT_TYPES else None}


def _blank(item, note):
    item.update(value=None, note=note)


def _clean(key, raw, page_count):
    raw = raw if isinstance(raw, dict) else {}
    text = lambda name: str(raw[name]).strip() or None if raw.get(name) is not None else None
    item = {"value": text("value"), "printed": text("printed_text"), "page": None, "box": None, "note": ""}
    if isinstance(raw.get("page"), int) and 1 <= raw["page"] <= page_count:
        item["page"] = raw["page"]
    elif page_count == 1:
        item["page"] = 1
    box = raw.get("box")
    if (isinstance(box, list) and len(box) == 4 and all(isinstance(n, int) and 0 <= n <= 1000 for n in box)
            and box[0] < box[2] and box[1] < box[3]):
        item["box"] = box
    if item["value"] is None:
        if item["printed"]:
            item["note"] = "Printed, but not clear enough to use"
        return item
    if not item["printed"]:
        _blank(item, "The AI couldn't show where this is printed")
    elif key in NUMBERS:
        value, printed = number(item["value"]), number(item["printed"])
        if printed is None or value != printed:
            _blank(item, "The number isn't clear enough to use")
            if printed is not None:
                item["reconvert"] = (str(printed), "")
        else:
            item["value"] = str(value)
    elif key in DATES:
        _check_date(item)
    elif key == "currency":
        item["value"] = "USD" if item["printed"].upper() in ("$", "USD", "US$", "US DOLLARS") else item["printed"].upper()
    elif key == "prices_include_tax":
        item["value"] = "yes" if item["value"].lower() == "yes" else None
    elif key in DIGITS and re.sub(r"\D", "", item["value"]) == re.sub(r"\D", "", item["printed"]) != "":
        pass  # the same digits, with or without spaces, dashes and brackets
    elif re.sub(r"\s", "", item["value"]).lower() not in re.sub(r"\s", "", item["printed"]).lower():
        _blank(item, "The AI's reading doesn't match the printed text")
    return item


def number(text):
    """'$1,080.00' becomes 1080.00. Returns None for anything that isn't one clear number."""
    text = text or ""
    found = re.findall(r"\d[\d.,]*", text)
    if len(found) != 1 or re.search(r"[-−]\s*\$?\s*\d|\(\$?[\d.,]+\)", text):  # several numbers, or a negative one
        return None
    if not re.fullmatch(r"(\d{1,3}(,\d{3})+|\d+)(\.\d+)?", found[0]):
        return None
    return Decimal(found[0].replace(",", ""))


def _check_date(item):
    """The date must agree with the printed digits. 12/01/2026 is read as month/day, the US order."""
    try:
        day = date.fromisoformat(item["value"])
    except ValueError:
        day = None
    parts = [int(n) for n in re.findall(r"\d+", item["printed"])]
    if len(parts) == 3 and parts[0] < 1000:  # all digits, such as 12/01/2026
        year = parts[2] if parts[2] > 99 else 2000 + parts[2]
        us_order = parts[0] <= 12
        note = "Read as month/day/year" if us_order and parts[1] <= 12 and parts[0] != parts[1] else ""
        try:
            expected = date(year, parts[0], parts[1]) if us_order else date(year, parts[1], parts[0])
        except ValueError:
            return _blank(item, "The date isn't clear enough to use")
        if day != expected:
            _blank(item, "The date could be read in more than one way")
            item["reconvert"] = (expected.isoformat(), note)
        elif note:
            item["note"] = note
    elif day is None:
        _blank(item, "The date isn't clear enough to use")
    elif day.day not in parts:
        _blank(item, "The date isn't clear enough to use")
