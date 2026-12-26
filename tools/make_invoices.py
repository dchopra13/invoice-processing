"""Creates the sample invoice PDFs. Not part of the app.

Vendor contact, tax and bank details come from data/vendors.csv, so an invoice always matches the vendor file.
Run: python tools/make_invoices.py
"""
import csv
import io
import random
import time
from decimal import Decimal
from pathlib import Path

import pypdfium2 as pdfium
from PIL import Image, ImageFilter
from reportlab.lib.colors import HexColor, black, white
from reportlab.lib.pagesizes import A4, LETTER
from reportlab.pdfgen import canvas

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "samples" / "invoices"
VENDORS = {v["vendor_id"]: v for v in csv.DictReader((ROOT / "data" / "vendors.csv").open(encoding="utf-8"))}


def money(value):
    return f"${Decimal(value):,.2f}"


def new_page(filename, size, title):
    c = canvas.Canvas(str(OUT / filename), pagesize=size, invariant=1)
    c.setTitle(title)
    return c


def harbor():
    """Traditional: black and white, serif, ruled table, vendor details at the top."""
    v = VENDORS["V-001"]
    c = new_page("harbor-paper-HP-20418.pdf", LETTER, "Invoice HP-20418")
    w, h = LETTER
    left, right = 54, w - 54

    c.setFont("Times-Bold", 20)
    c.drawString(left, h - 66, v["name"])
    c.setFont("Times-Roman", 10)
    for i, line in enumerate(["18 Wharf Road, Portside, ME 04100", f"Phone {v['phone']}   {v['email']}", f"Tax ID {v['tax_id']}"]):
        c.drawString(left, h - 84 - i * 13, line)
    c.setFont("Times-Bold", 24)
    c.drawRightString(right, h - 66, "INVOICE")
    c.line(left, h - 124, right, h - 124)

    c.setFont("Times-Bold", 11)
    c.drawString(left, h - 148, "Bill To:")
    c.setFont("Times-Roman", 11)
    for i, line in enumerate(["Alder & Vale Inc.", "Accounts Payable", "200 Orchard Street", "Fairmont, MA 01000"]):
        c.drawString(left, h - 164 - i * 14, line)
    for i, (label, value) in enumerate([
        ("Invoice Number:", "HP-20418"), ("Invoice Date:", "12/01/2026"), ("Due Date:", "12/31/2026"),
        ("Purchase Order:", "PO-1001"), ("Terms:", "Net 30"),
    ]):
        c.setFont("Times-Bold", 11)
        c.drawString(360, h - 148 - i * 15, label)
        c.setFont("Times-Roman", 11)
        c.drawRightString(right, h - 148 - i * 15, value)

    cols = [left, 100, 150, 400, 480, right]
    top, row = h - 250, 22
    rows = [("20", "case", "Copy paper, letter size, 20 lb", "$45.00", "$900.00"),
            ("10", "box", "Envelopes, #10 white, box of 500", "$18.00", "$180.00")]
    c.setFont("Times-Bold", 11)
    for x, label in zip(cols, ["Qty", "Unit", "Description", "Unit Price", "Amount"]):
        c.drawString(x + 5, top - 15, label)
    c.setFont("Times-Roman", 11)
    for i, r in enumerate(rows, 1):
        y = top - row * i - 15
        for j, value in enumerate(r):
            if j < 3:
                c.drawString(cols[j] + 5, y, value)
            else:
                c.drawRightString(cols[j + 1] - 5, y, value)
    bottom = top - row * 3
    for i in range(4):
        c.line(left, top - row * i, right, top - row * i)
    for x in cols:
        c.line(x, top, x, bottom)

    for i, (label, value) in enumerate([("Subtotal", "$1,080.00"), ("Sales Tax (8%)", "$86.40"), ("TOTAL DUE", "$1,166.40")]):
        c.setFont("Times-Bold" if i == 2 else "Times-Roman", 12 if i == 2 else 11)
        y = bottom - 24 - i * 18
        c.drawString(400, y, label)
        c.drawRightString(right - 5, y, value)
    c.line(400, bottom - 48, right, bottom - 48)

    c.setFont("Times-Bold", 11)
    c.drawString(left, 150, "Remit payment to:")
    c.setFont("Times-Roman", 11)
    for i, line in enumerate([f"Bank: {v['bank_name']}", f"Routing Number: {v['bank_routing_number']}",
                              f"Account Number: {v['bank_account_number']}", f"Account Name: {v['name']}"]):
        c.drawString(left, 134 - i * 14, line)
    c.setFont("Times-Italic", 10)
    c.drawCentredString(w / 2, 50, "Thank you for your business.")
    c.save()


def brightdesk():
    """Modern: colour band, sans serif, different labels and column order, tax ID in the footer."""
    v = VENDORS["V-002"]
    shown_name = "BrightDesk Office Supplies LLC"  # deliberately differs from the vendor file
    teal, pale, grey, dark = HexColor("#0F766E"), HexColor("#ECFDF5"), HexColor("#64748B"), HexColor("#0F172A")
    c = new_page("brightdesk-BD-2291.pdf", A4, "Invoice BD-2291")
    w, h = A4
    left, right = 48, w - 48

    c.setFillColor(teal)
    c.rect(0, h - 110, w, 110, fill=1, stroke=0)
    c.setFillColor(white)
    c.setFont("Helvetica-Bold", 21)
    c.drawString(left, h - 56, shown_name)
    c.setFont("Helvetica", 10)
    c.drawString(left, h - 76, "Furniture and equipment for better workspaces")
    c.setFont("Helvetica-Bold", 12)
    c.drawRightString(right, h - 76, "Invoice")

    fields = [("INVOICE NO.", "BD-2291"), ("ISSUED", "14 December 2026"), ("PAY BY", "13 January 2027"), ("YOUR ORDER REF", "PO-1007")]
    for i, (label, value) in enumerate(fields):
        x = left + i * 127
        c.setFillColor(grey)
        c.setFont("Helvetica", 8)
        c.drawString(x, h - 144, label)
        c.setFillColor(dark)
        c.setFont("Helvetica-Bold", 11)
        c.drawString(x, h - 160, value)
    c.setFillColor(grey)
    c.setFont("Helvetica", 8)
    c.drawString(left, h - 196, "CUSTOMER")
    c.setFillColor(dark)
    c.setFont("Helvetica", 11)
    c.drawString(left, h - 212, "Alder & Vale Inc., Accounts Payable")
    c.drawString(left, h - 227, "200 Orchard Street, Fairmont, MA 01000")

    top = h - 270
    c.setFillColor(pale)
    c.rect(left, top - 24, right - left, 24, fill=1, stroke=0)
    c.setFillColor(teal)
    c.setFont("Helvetica-Bold", 10)
    c.drawString(left + 10, top - 16, "Item")
    c.drawRightString(350, top - 16, "Price each")
    c.drawRightString(425, top - 16, "Units")
    c.drawRightString(right - 10, top - 16, "Line total")
    c.setStrokeColor(HexColor("#CBD5E1"))
    for i, (item, price, units, total) in enumerate([
        ("Ergonomic task chair (black)", "$150.00", "6", "$900.00"),
        ("Workstation desk, 1400 mm", "$400.00", "5", "$2,000.00"),
    ]):
        y = top - 48 - i * 34
        c.setFillColor(dark)
        c.setFont("Helvetica", 11)
        c.drawString(left + 10, y, item)
        c.drawRightString(350, y, price)
        c.drawRightString(425, y, units)
        c.drawRightString(right - 10, y, total)
        c.line(left, y - 13, right, y - 13)

    y = top - 145
    c.setFont("Helvetica", 11)
    for label, value in [("Net amount", "$2,900.00"), ("Tax at 8%", "$232.00")]:
        c.drawString(350, y, label)
        c.drawRightString(right - 10, y, value)
        y -= 20
    c.setFillColor(teal)
    c.rect(338, y - 16, right - 338, 30, fill=1, stroke=0)
    c.setFillColor(white)
    c.setFont("Helvetica-Bold", 12)
    c.drawString(350, y - 5, "Amount due")
    c.drawRightString(right - 10, y - 5, "$3,132.00")

    c.setFillColor(teal)
    c.setFont("Helvetica-Bold", 10)
    c.drawString(left, 190, "How to pay")
    c.setFillColor(dark)
    c.setFont("Helvetica", 10)
    c.drawString(left, 174, f"Bank transfer to {v['bank_name']}")
    c.drawString(left, 160, f"Routing {v['bank_routing_number']}   |   Account {v['bank_account_number']}")
    c.drawString(left, 146, "Please quote BD-2291 with your payment.")
    c.line(left, 74, right, 74)
    c.setFillColor(grey)
    c.setFont("Helvetica", 8)
    c.drawString(left, 58, f"{shown_name}   |   Tax ID {v['tax_id']}   |   {v['phone']}   |   {v['email']}")
    c.save()


def cedarline():
    """Warm and informal. Every price already includes tax."""
    v = VENDORS["V-003"]
    rust, dark, pale = HexColor("#9A3412"), HexColor("#292524"), HexColor("#FFF7ED")
    c = new_page("cedarline-CC-0871.pdf", LETTER, "Invoice")
    w, h = LETTER
    c.setFillColor(pale)
    c.rect(0, 0, 178, h, fill=1, stroke=0)
    c.setFillColor(rust)
    c.setFont("Times-BoldItalic", 24)
    c.drawString(24, h - 64, "Cedarline")
    c.drawString(24, h - 90, "Catering")
    side = [("From", [v["name"], v["phone"], v["email"], f"Tax ID {v['tax_id']}"]),
            ("Invoice", ["CC-0871"]), ("Date", ["Dec 3, 2026"]), ("Payment due", ["Jan 2, 2027"]), ("Your PO", ["PO-1004"]),
            ("Bank details", [v["bank_name"], f"Routing {v['bank_routing_number']}", f"Account {v['bank_account_number']}"])]
    y = h - 140
    for label, values in side:
        c.setFillColor(rust)
        c.setFont("Helvetica-Bold", 9)
        c.drawString(24, y, label)
        c.setFillColor(dark)
        c.setFont("Helvetica", 9.5)
        for value in values:
            y -= 14
            c.drawString(24, y, value)
        y -= 28
    left, right = 210, w - 44
    c.setFont("Times-Bold", 26)
    c.drawString(left, h - 64, "Invoice")
    c.setFont("Helvetica", 11)
    c.drawString(left, h - 96, "For Alder & Vale Inc., 200 Orchard Street, Fairmont, MA 01000")
    c.setStrokeColor(rust)
    c.line(left, h - 140, right, h - 140)
    c.setFont("Helvetica-Bold", 10)
    c.drawString(left, h - 158, "What we served")
    c.drawRightString(410, h - 158, "How many")
    c.drawRightString(490, h - 158, "Each")
    c.drawRightString(right, h - 158, "Amount")
    c.line(left, h - 168, right, h - 168)
    c.setFont("Helvetica", 11)
    c.drawString(left, h - 190, "Team lunch, serves 25")
    c.drawRightString(410, h - 190, "4")
    c.drawRightString(490, h - 190, "$270.00")
    c.drawRightString(right, h - 190, "$1,080.00")
    c.line(left, h - 206, right, h - 206)
    c.setFont("Times-Bold", 17)
    c.drawString(330, h - 242, "Total to pay")
    c.drawRightString(right, h - 242, "$1,080.00")
    c.setFont("Helvetica", 10)
    c.drawString(330, h - 262, "Includes sales tax at 8%")
    c.drawRightString(right, h - 262, "$80.00")
    c.setFont("Times-Italic", 12)
    c.drawString(left, h - 310, "All prices include sales tax.")
    c.save()


def ironbridge():
    """A paper invoice that has been scanned: pictures only, slightly tilted, with no text inside the PDF."""
    v = VENDORS["V-004"]
    buffer = io.BytesIO()
    w, h = LETTER
    c = canvas.Canvas(buffer, pagesize=LETTER, invariant=1)
    c.rect(54, h - 112, w - 108, 58)
    c.setFont("Helvetica-Bold", 20)
    c.drawString(68, h - 80, "IRONBRIDGE FACILITIES")
    c.setFont("Helvetica", 10)
    c.drawString(68, h - 98, f"{v['phone']}   {v['email']}   Tax ID {v['tax_id']}")
    c.setFont("Helvetica-Bold", 15)
    c.drawString(54, h - 146, "SERVICE INVOICE")
    y = h - 174
    for label, value in [("Invoice no.", "IF-3307"), ("Invoice date", "November 30, 2026"), ("Payment due", "December 30, 2026"),
                         ("Purchase order", "PO-1005"), ("Service period", "November 1, 2026 to November 30, 2026"),
                         ("Customer", "Alder & Vale Inc., 200 Orchard Street, Fairmont, MA 01000")]:
        c.setFont("Helvetica-Bold", 11)
        c.drawString(54, y, label)
        c.setFont("Helvetica", 11)
        c.drawString(160, y, value)
        y -= 19
    y -= 20
    c.setFont("Helvetica-Bold", 11)
    c.drawString(60, y, "Service")
    c.drawRightString(370, y, "Visits")
    c.drawRightString(460, y, "Rate")
    c.drawRightString(w - 60, y, "Total")
    c.line(54, y - 7, w - 54, y - 7)
    c.setFont("Helvetica", 11)
    c.drawString(60, y - 26, "Office cleaning visit")
    c.drawRightString(370, y - 26, "4")
    c.drawRightString(460, y - 26, "$120.00")
    c.drawRightString(w - 60, y - 26, "$480.00")
    c.line(54, y - 40, w - 54, y - 40)
    for i, (label, value) in enumerate([("Net", "$480.00"), ("Sales tax 8%", "$38.40"), ("BALANCE DUE", "$518.40")]):
        c.setFont("Helvetica-Bold" if i == 2 else "Helvetica", 12)
        c.drawString(370, y - 66 - i * 20, label)
        c.drawRightString(w - 60, y - 66 - i * 20, value)
    c.setFont("Helvetica", 11)
    for i, line in enumerate(["Pay by bank transfer", f"Bank: {v['bank_name']}", f"Routing number: {v['bank_routing_number']}", f"Account number: {v['bank_account_number']}"]):
        c.drawString(54, 200 - i * 16, line)
    c.save()

    page = pdfium.PdfDocument(buffer.getvalue())[0].render(scale=200 / 72).to_pil().convert("L")
    page = page.rotate(0.6, fillcolor=250, resample=Image.Resampling.BICUBIC).filter(ImageFilter.GaussianBlur(0.6))
    grain = Image.frombytes("L", page.size, random.Random(3307).randbytes(page.width * page.height))
    page = Image.blend(page, grain, 0.09)
    page.save(OUT / "ironbridge-IF-3307.pdf", "PDF", resolution=200, quality=80,
              creationDate=time.gmtime(0), modDate=time.gmtime(0))


def kestrel():
    """Two pages. The items run over, and the totals are on page 2."""
    v = VENDORS["V-005"]
    items = [l for l in csv.DictReader((ROOT / "data" / "po_lines.csv").open(encoding="utf-8")) if l["po_number"] == "PO-1006"]
    navy, grey = HexColor("#1E3A5F"), HexColor("#64748B")
    c = new_page("kestrel-KT-118264.pdf", A4, "Invoice")
    w, h = A4
    left, right = 46, w - 46

    def top(number):
        c.setFillColor(navy)
        c.setFont("Helvetica-Bold", 17)
        c.drawString(left, h - 56, v["name"])
        c.setFillColor(grey)
        c.setFont("Helvetica", 9)
        c.drawRightString(right, h - 50, f"Page {number} of 2")
        c.drawRightString(right, h - 63, "Invoice KT-118264")
        c.setStrokeColor(navy)
        c.setLineWidth(2)
        c.line(left, h - 74, right, h - 74)
        c.setLineWidth(0.5)

    def table(y, start, end):
        c.setFillColor(navy)
        c.setFont("Helvetica-Bold", 10)
        c.drawString(left, y, "#")
        c.drawString(left + 26, y, "Product")
        c.drawRightString(350, y, "Qty")
        c.drawRightString(440, y, "Unit price")
        c.drawRightString(right, y, "Extended")
        c.setFillColor(black)
        c.setFont("Helvetica", 10.5)
        for l in items[start:end]:
            y -= 34
            c.drawString(left, y, l["line_number"])
            c.drawString(left + 26, y, l["description"])
            c.drawRightString(350, y, l["quantity_ordered"])
            c.drawRightString(440, y, money(l["unit_price"]))
            c.drawRightString(right, y, money(Decimal(l["quantity_ordered"]) * Decimal(l["unit_price"])))
            c.line(left, y - 12, right, y - 12)
        return y

    top(1)
    c.setFillColor(black)
    for i, (label, value) in enumerate([("Invoice number", "KT-118264"), ("Invoice date", "2026-12-09"), ("Due date", "2027-01-08"), ("Customer PO", "PO-1006"), ("Currency", "USD")]):
        c.setFont("Helvetica-Bold", 10)
        c.drawString(left, h - 104 - i * 16, label)
        c.setFont("Helvetica", 10)
        c.drawString(left + 100, h - 104 - i * 16, value)
    for i, line in enumerate(["Ship and bill to", "Alder & Vale Inc.", "200 Orchard Street", "Fairmont, MA 01000"]):
        c.drawString(350, h - 104 - i * 16, line)
    y = table(h - 220, 0, 8)
    c.setFillColor(grey)
    c.setFont("Helvetica-Oblique", 10)
    c.drawRightString(right, y - 36, "Continued on page 2")
    c.showPage()

    top(2)
    y = table(h - 110, 8, 12)
    subtotal = sum(Decimal(l["quantity_ordered"]) * Decimal(l["unit_price"]) for l in items)
    tax = subtotal * Decimal("0.08")
    for i, (label, value) in enumerate([("Subtotal", subtotal), ("Tax (8.00%)", tax), ("Invoice total", subtotal + tax)]):
        c.setFont("Helvetica-Bold" if i == 2 else "Helvetica", 11)
        c.drawString(350, y - 46 - i * 20, label)
        c.drawRightString(right, y - 46 - i * 20, money(value))
    c.setFont("Helvetica", 10)
    for i, line in enumerate([f"Payment to {v['bank_name']}", f"Routing {v['bank_routing_number']}", f"Account {v['bank_account_number']}",
                              f"Tax ID {v['tax_id']}", f"Questions: {v['phone']} or {v['email']}"]):
        c.drawString(left, y - 160 - i * 15, line)
    c.save()


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    for make in (harbor, brightdesk, cedarline, ironbridge, kestrel):
        make()
    print("Created:", *sorted(p.name for p in OUT.glob("*.pdf")))
