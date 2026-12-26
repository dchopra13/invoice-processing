"""Creates the sample invoice PDFs. Not part of the app.

Vendor contact, tax and bank details come from data/vendors.csv, so an invoice always matches the vendor file.
Run: python tools/make_invoices.py
"""
import csv
from decimal import Decimal
from pathlib import Path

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


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    harbor()
    brightdesk()
    print("Created:", *sorted(p.name for p in OUT.glob("*.pdf")))
