"""Creates the edge-case sample PDFs in samples/edge_cases. Not part of the app.

Layouts echo each vendor's happy-path invoice. Contact and bank details come from the vendor file unless a case changes them.
Run: python tools/make_edge_cases.py
"""
import csv
import io
import random
import time
from pathlib import Path

import pypdfium2 as pdfium
from PIL import Image, ImageFilter
from reportlab.lib.colors import HexColor, black, white
from reportlab.lib.pagesizes import A4, LETTER
from reportlab.pdfgen import canvas

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "samples" / "edge_cases"
VENDORS = {v["vendor_id"]: v for v in csv.DictReader((ROOT / "data" / "vendors.csv").open(encoding="utf-8"))}
ADDRESS = "200 Orchard Street, Fairmont, MA 01000"
PAPER = "Copy paper, letter size, 20 lb"


def page(target, size):
    c = canvas.Canvas(target if isinstance(target, io.BytesIO) else str(OUT / target), pagesize=size, invariant=1)
    c.setTitle("Document")
    return c


def pairs(c, x, y, items, step, fonts, size, gap=105, right=None):
    """Draws label and value pairs down the page. Returns the next y."""
    for label, value in items:
        c.setFont(fonts[0], size)
        c.drawString(x, y, label)
        c.setFont(fonts[1], size)
        c.drawRightString(right, y, value) if right else c.drawString(x + gap, y, value)
        y -= step
    return y


def harbor(file, number, date, due, quantity, amount, tax, total, po=None):
    """Traditional: black and white, serif, ruled table."""
    v, (w, h) = VENDORS["V-001"], LETTER
    c = page(file, LETTER)
    left, right, fonts = 54, w - 54, ("Times-Bold", "Times-Roman")
    c.setFont("Times-Bold", 20)
    c.drawString(left, h - 66, v["name"])
    c.setFont("Times-Bold", 24)
    c.drawRightString(right, h - 66, "INVOICE")
    c.setFont("Times-Roman", 10)
    for i, line in enumerate(["18 Wharf Road, Portside, ME 04100", f"Phone {v['phone']}   {v['email']}", f"Tax ID {v['tax_id']}"]):
        c.drawString(left, h - 84 - i * 13, line)
    c.line(left, h - 124, right, h - 124)
    c.setFont("Times-Bold", 11)
    c.drawString(left, h - 148, "Bill To:")
    c.setFont("Times-Roman", 11)
    for i, line in enumerate(["Alder & Vale Inc.", "Accounts Payable", "200 Orchard Street", "Fairmont, MA 01000"]):
        c.drawString(left, h - 164 - i * 14, line)
    details = [("Invoice Number:", number), ("Invoice Date:", date), ("Due Date:", due)] + ([("Purchase Order:", po)] if po else []) + [("Terms:", "Net 30")]
    pairs(c, 360, h - 148, details, 15, fonts, 11, right=right)
    cols, top = [left, 100, 150, 400, 480, right], h - 250
    for font, y, values in [("Times-Bold", top - 15, ["Qty", "Unit", "Description", "Unit Price", "Amount"]),
                            ("Times-Roman", top - 37, [quantity, "case", PAPER, "$45.00", amount])]:
        c.setFont(font, 11)
        for x, value in zip(cols, values):
            c.drawString(x + 5, y, value)
    for y in (top, top - 22, top - 44):
        c.line(left, y, right, y)
    for x in cols:
        c.line(x, top, x, top - 44)
    y = pairs(c, 400, top - 68, [("Subtotal", amount), ("Sales Tax (8%)", tax)], 18, ("Times-Roman",) * 2, 11, right=right - 5)
    pairs(c, 400, y, [("TOTAL DUE", total)], 18, ("Times-Bold",) * 2, 12, right=right - 5)
    pairs(c, left, 150, [("Remit payment to:", ""), ("Bank:", v["bank_name"]), ("Routing Number:", v["bank_routing_number"]),
                         ("Account Number:", v["bank_account_number"])], 15, fonts, 11)
    c.save()


def brightdesk(file, number, date, due, lines, net, tax, total, po=None, customer="Alder & Vale Inc.", quote=False):
    """Modern: colour band, sans serif, tax ID in the footer. Also used for the quotation."""
    v, (w, h) = VENDORS["V-002"], A4
    shown = "BrightDesk Office Supplies LLC"
    teal, pale, grey, dark = HexColor("#0F766E"), HexColor("#ECFDF5"), HexColor("#64748B"), HexColor("#0F172A")
    c = page(file, A4)
    left, right = 48, w - 48
    c.setFillColor(teal)
    c.rect(0, h - 110, w, 110, fill=1, stroke=0)
    c.setFillColor(white)
    c.setFont("Helvetica-Bold", 21)
    c.drawString(left, h - 56, shown)
    c.setFont("Helvetica", 10)
    c.drawString(left, h - 76, "Furniture and equipment for better workspaces")
    c.setFont("Helvetica-Bold", 16 if quote else 12)
    c.drawRightString(right, h - 76, "Quotation" if quote else "Invoice")
    fields = [("QUOTE NO." if quote else "INVOICE NO.", number), ("PREPARED" if quote else "ISSUED", date), ("VALID UNTIL" if quote else "PAY BY", due)]
    for i, (label, value) in enumerate(fields + ([("YOUR ORDER REF", po)] if po else [])):
        c.setFillColor(grey)
        c.setFont("Helvetica", 8)
        c.drawString(left + i * 127, h - 144, label)
        c.setFillColor(dark)
        c.setFont("Helvetica-Bold", 11)
        c.drawString(left + i * 127, h - 160, value)
    c.setFillColor(grey)
    c.setFont("Helvetica", 8)
    c.drawString(left, h - 196, "PREPARED FOR" if quote else "BILLED TO")
    c.setFillColor(dark)
    c.setFont("Helvetica-Bold", 11)
    c.drawString(left, h - 212, customer)
    c.setFont("Helvetica", 11)
    c.drawString(left, h - 227, ADDRESS)
    top = h - 270
    c.setFillColor(pale)
    c.rect(left, top - 24, right - left, 24, fill=1, stroke=0)
    c.setFillColor(teal)
    c.setFont("Helvetica-Bold", 10)
    xs = (350, 425, right - 10)
    for y, values in [(top - 16, ("Item", "Price each", "Units", "Line total")), *((top - 48 - i * 34, l) for i, l in enumerate(lines))]:
        c.drawString(left + 10, y, values[0])
        for x, value in zip(xs, values[1:]):
            c.drawRightString(x, y, value)
        c.setFillColor(dark)
        c.setFont("Helvetica", 11)
    y = top - 48 - len(lines) * 34 - 20
    y = pairs(c, 350, y, [("Net amount", net), ("Tax at 8%", tax)], 20, ("Helvetica",) * 2, 11, right=right - 10)
    c.setFillColor(teal)
    c.rect(338, y - 16, right - 338, 30, fill=1, stroke=0)
    c.setFillColor(white)
    pairs(c, 350, y - 5, [("Quoted total" if quote else "Amount due", total)], 0, ("Helvetica-Bold",) * 2, 12, right=right - 10)
    c.setFillColor(dark)
    c.setFont("Helvetica", 10)
    notes = (["This is not a request for payment.", "To accept, reply with a purchase order number."] if quote else
             [f"Bank transfer to {v['bank_name']}", f"Routing {v['bank_routing_number']}   |   Account {v['bank_account_number']}", f"Please quote {number} with your payment."])
    for i, line in enumerate(notes):
        c.drawString(left, 174 - i * 14, line)
    c.setFillColor(grey)
    c.setFont("Helvetica", 8)
    c.drawString(left, 58, f"{shown}   |   Tax ID {v['tax_id']}   |   {v['phone']}   |   {v['email']}")
    c.save()


def cedarline(file, number, date, due, po, lines, net, tax, total, event=None, account=None, phone=None, routing=None, bank=None):
    """Warm and informal, with details in a side panel. lines are (what, how many, each, amount); a lump sum has blanks."""
    v, (w, h) = VENDORS["V-003"], LETTER
    rust, dark, pale = HexColor("#9A3412"), HexColor("#292524"), HexColor("#FFF7ED")
    c = page(file, LETTER)
    c.setFillColor(pale)
    c.rect(0, 0, 178, h, fill=1, stroke=0)
    c.setFillColor(rust)
    c.setFont("Times-BoldItalic", 24)
    c.drawString(24, h - 64, "Cedarline")
    c.drawString(24, h - 90, "Catering")
    side = [("From", [v["name"], phone or v["phone"], v["email"], f"Tax ID {v['tax_id']}"])]
    side += [(label, [value]) for label, value in [("Invoice", number), ("Date", date), ("Event date", event), ("Payment due", due), ("Your PO", po)] if value]
    side.append(("Bank details", [bank or v["bank_name"], f"Routing {routing or v['bank_routing_number']}", f"Account {account or v['bank_account_number']}"]))
    y = h - 136
    for label, values in side:
        c.setFillColor(rust)
        c.setFont("Helvetica-Bold", 9)
        c.drawString(24, y, label)
        c.setFillColor(dark)
        c.setFont("Helvetica", 9.5)
        for value in values:
            y -= 14
            c.drawString(24, y, value)
        y -= 26
    left, right = 210, w - 44
    c.setFont("Times-Bold", 26)
    c.drawString(left, h - 64, "Invoice")
    c.setFont("Helvetica", 11)
    c.drawString(left, h - 96, f"For Alder & Vale Inc., {ADDRESS}")
    c.setStrokeColor(rust)
    c.line(left, h - 140, right, h - 140)
    c.setFont("Helvetica-Bold", 10)
    itemised = bool(lines[0][1])
    heads = ("What we served", "How many" if itemised else "", "Each" if itemised else "", "Amount")
    y = h - 158
    for values in (heads, *lines):
        c.drawString(left, y, values[0])
        for x, value in zip((410, 490, right), values[1:]):
            c.drawRightString(x, y, value)
        c.line(left, y - 10, right, y - 10)
        c.setFont("Helvetica", 11)
        y -= 32
    y = pairs(c, 330, y - 8, [("Before tax", net), ("Sales tax at 8%", tax)], 18, ("Helvetica",) * 2, 11, right=right)
    pairs(c, 330, y - 6, [("Total to pay", total)], 0, ("Times-Bold",) * 2, 17, right=right)
    c.save()


def ironbridge(file, number, date, due, lines, net, tax, total, service, scan=None):
    """Plain service invoice. scan is (angle, seed): the page becomes a tilted, grainy picture with no text inside."""
    v, (w, h) = VENDORS["V-004"], LETTER
    buffer = io.BytesIO()
    c = page(buffer if scan else file, LETTER)
    c.rect(54, h - 112, w - 108, 58)
    c.setFont("Helvetica-Bold", 20)
    c.drawString(68, h - 80, "IRONBRIDGE FACILITIES")
    c.setFont("Helvetica", 10)
    c.drawString(68, h - 98, f"{v['phone']}   {v['email']}   Tax ID {v['tax_id']}")
    c.setFont("Helvetica-Bold", 15)
    c.drawString(54, h - 146, "SERVICE INVOICE")
    fonts = ("Helvetica-Bold", "Helvetica")
    y = pairs(c, 54, h - 174, [("Invoice no.", number), ("Invoice date", date), ("Payment due", due), ("Purchase order", "PO-1005"), service,
                               ("Customer", f"Alder & Vale Inc., {ADDRESS}")], 19, fonts, 11, gap=106) - 20
    c.setFont("Helvetica-Bold", 11)
    for i, values in enumerate([("Service", "Visits", "Rate", "Total"), *lines]):
        c.drawString(60, y, values[0])
        for x, value in zip((370, 460, w - 60), values[1:]):
            c.drawRightString(x, y, value)
        c.line(54, y - 8, w - 54, y - 8)
        c.setFont("Helvetica", 11)
        y -= 28
    y = pairs(c, 370, y - 12, [("Net", net), ("Sales tax 8%", tax)], 20, ("Helvetica",) * 2, 12, right=w - 60)
    pairs(c, 370, y, [("BALANCE DUE", total)], 20, ("Helvetica-Bold",) * 2, 12, right=w - 60)
    c.setFont("Helvetica", 11)
    for i, line in enumerate(["Pay by bank transfer", f"Bank: {v['bank_name']}", f"Routing number: {v['bank_routing_number']}", f"Account number: {v['bank_account_number']}"]):
        c.drawString(54, 200 - i * 16, line)
    c.save()
    if scan:
        angle, seed = scan
        image = pdfium.PdfDocument(buffer.getvalue())[0].render(scale=200 / 72).to_pil().convert("L")
        image = image.rotate(angle, fillcolor=250, resample=Image.Resampling.BICUBIC).filter(ImageFilter.GaussianBlur(0.6))
        grain = Image.frombytes("L", image.size, random.Random(seed).randbytes(image.width * image.height))
        Image.blend(image, grain, 0.09).save(OUT / file, "PDF", resolution=200, quality=80, creationDate=time.gmtime(0), modDate=time.gmtime(0))


def kestrel(file):
    """Tax worked out line by line, which comes to one cent more than tax on the total."""
    v, (w, h) = VENDORS["V-005"], A4
    navy = HexColor("#1E3A5F")
    c = page(file, A4)
    left, right = 46, w - 46
    c.setFillColor(navy)
    c.setFont("Helvetica-Bold", 17)
    c.drawString(left, h - 56, v["name"])
    c.drawRightString(right, h - 56, "Invoice")
    c.line(left, h - 74, right, h - 74)
    c.setFillColor(black)
    pairs(c, left, h - 104, [("Invoice number", "KT-118301"), ("Invoice date", "2026-12-11"), ("Due date", "2027-01-10"), ("Customer PO", "PO-1013"), ("Currency", "USD")], 16, ("Helvetica-Bold", "Helvetica"), 10)
    for i, line in enumerate(["Ship and bill to", "Alder & Vale Inc.", "200 Orchard Street", "Fairmont, MA 01000"]):
        c.drawString(350, h - 104 - i * 16, line)
    c.setFont("Helvetica-Bold", 10)
    y = h - 220
    for values in [("#", "Product", "Qty", "Unit price", "Extended"), ("1", "USB-C charger, 65 W", "6", "$24.95", "$149.70"), ("2", "Cable organiser box", "3", "$14.95", "$44.85")]:
        c.drawString(left, y, values[0])
        c.drawString(left + 26, y, values[1])
        for x, value in zip((350, 440, right), values[2:]):
            c.drawRightString(x, y, value)
        c.line(left, y - 12, right, y - 12)
        c.setFont("Helvetica", 10.5)
        y -= 34
    y = pairs(c, 350, y - 16, [("Subtotal", "$194.55"), ("Tax (8.00%)", "$15.57")], 20, ("Helvetica",) * 2, 11, right=right)
    pairs(c, 350, y, [("Invoice total", "$210.12")], 20, ("Helvetica-Bold",) * 2, 11, right=right)
    c.setFont("Helvetica", 10)
    for i, line in enumerate([f"Payment to {v['bank_name']}", f"Routing {v['bank_routing_number']}", f"Account {v['bank_account_number']}", f"Tax ID {v['tax_id']}", f"Questions: {v['phone']} or {v['email']}"]):
        c.drawString(left, 200 - i * 15, line)
    c.save()


def fernhill(file):
    """A small sign maker: centred, spare, typewriter style."""
    v, (w, h) = VENDORS["V-006"], LETTER
    c = page(file, LETTER)
    c.setFont("Courier-Bold", 22)
    c.drawCentredString(w / 2, h - 80, v["name"].upper())
    c.setFont("Courier", 10)
    c.drawCentredString(w / 2, h - 98, f"{v['phone']}  {v['email']}  Tax ID {v['tax_id']}")
    fonts = ("Courier-Bold", "Courier")
    y = pairs(c, 90, h - 150, [("INVOICE", "FS-0142"), ("Date", "December 15, 2026"), ("Due", "January 14, 2027"), ("Your PO", "PO-1015"), ("Bill to", "Alder & Vale Inc.")], 18, fonts, 11, gap=100)
    c.line(90, y - 4, w - 90, y - 4)
    y = pairs(c, 90, y - 30, [("Lobby sign, brushed steel", ""), ("Quantity", "1"), ("Price each", "$420.00"), ("Line total", "$420.00")], 18, ("Courier",) * 2, 11, right=w - 90)
    c.line(90, y, w - 90, y)
    pairs(c, 90, y - 26, [("Subtotal", "$420.00"), ("Sales tax 8%", "$33.60"), ("Total due", "$453.60")], 18, fonts, 11, right=w - 90)
    pairs(c, 90, 180, [("Bank", v["bank_name"]), ("Routing", v["bank_routing_number"]), ("Account", v["bank_account_number"])], 16, fonts, 10, gap=100)
    c.save()


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    # Level 1
    harbor("harbor-HP-20431.pdf", "HP-20431", "12/04/2026", "01/03/2027", "20", "$900.00", "$72.00", "$1,972.00", "PO-1012")
    kestrel("kestrel-KT-118301.pdf")
    cedarline("cedarline-CC-0878.pdf", "CC-0878", "Dec 7, 2026", "Jan 6, 2027", "PO-1014", [("Catering for our November events, as agreed", "", "", "$950.00")], "$950.00", "$76.00", "$1,026.00")
    chair, lamp = "Executive chair, leather", "Desk lamp, LED"
    brightdesk("brightdesk-BD-2302.pdf", "BD-2302", "16 December 2026", "15 January 2027", [(chair, "$165.00", "2", "$330.00"), (lamp, "$35.00", "3", "$105.00")],
               "$435.00", "$34.80", "$469.80", "PO-1008", "Alder & Vale Properties LLC")
    brightdesk("brightdesk-BD-2309.pdf", "BD-2309", "18 December 2026", "17 January 2027", [(chair, "$165.00", "2", "$330.00"), (lamp, "$35.00", "2", "$70.00")],
               "$400.00", "$32.00", "$432.00", "PO-1008", "Alder and Vale, Incorporated")
    cedarline("cedarline-no-number.pdf", None, None, "Jan 9, 2027", "PO-1014", [("Breakfast platter, serves 20", "2", "$130.00", "$260.00"), ("Coffee service, serves 20", "2", "$60.00", "$120.00")],
              "$380.00", "$30.40", "$410.40")
    brightdesk("brightdesk-QT-0558.pdf", "QT-0558", "9 December 2026", "8 January 2027", [("Meeting table, oak", "$780.00", "1", "$780.00")], "$780.00", "$62.40", "$842.40", quote=True)
    # Level 2
    harbor("harbor-HP-20455.pdf", "HP-20455", "12/08/2026", "01/07/2027", "25", "$1,125.00", "$90.00", "$1,215.00")
    harbor("harbor-HP-20462.pdf", "HP-20462", "12/15/2026", "01/14/2027", "35", "$1,575.00", "$126.00", "$1,701.00")
    # Level 3
    seat = "Office chair, black"
    brightdesk("brightdesk-BD-2318.pdf", "BD-2318", "21 December 2026", "20 January 2027", [(seat, "$150.00", "6", "$900.00")], "$900.00", "$72.00", "$972.00", "PO-1007")
    brightdesk("brightdesk-BD-2326.pdf", "BD-2326", "22 December 2026", "21 January 2027", [(seat, "$150.00", "4", "$600.00")], "$600.00", "$48.00", "$648.00", "PO-1007")
    ironbridge("ironbridge-IF-3316.pdf", "IF-3316", "December 7, 2026", "January 6, 2027", [("Carpet deep clean", "1", "$303.00", "$303.00")], "$303.00", "$24.24", "$327.24", ("Service date", "December 5, 2026"))
    ironbridge("ironbridge-IF-3324.pdf", "IF-3324", "December 21, 2026", "January 20, 2027", [("Carpet deep clean", "1", "$300.00", "$300.00"), ("Weekend call-out fee", "1", "$45.00", "$45.00")],
               "$345.00", "$27.60", "$372.60", ("Service date", "December 19, 2026"))
    # Level 4
    november = dict(date="November 30, 2026", due="December 30, 2026", lines=[("Office cleaning visit", "4", "$120.00", "$480.00")], net="$480.00", tax="$38.40", total="$518.40",
                    service=("Service period", "November 1, 2026 to November 30, 2026"))
    ironbridge("ironbridge-IF-3370.pdf", "IF-3370", scan=(-0.8, 3370), **november)
    ironbridge("ironbridge-IF-3307-rescan.pdf", "IF-3307", scan=(-0.4, 71), **november)
    ironbridge("ironbridge-IF-3341.pdf", "IF-3341", scan=(0.5, 3341), **{**november, "date": "December 24, 2026", "due": "January 23, 2027",
                                                                         "service": ("Service period", "December 1, 2026 to December 31, 2026")})
    reception = [("Holiday reception, serves 60", "1", "$600.00", "$600.00")]
    cedarline("cedarline-CC-0885.pdf", "CC-0885", "Dec 11, 2026", "Jan 10, 2027", "PO-1009", reception, "$600.00", "$48.00", "$648.00", event="Dec 10, 2026",
              bank="Fairhaven Bank", routing="990000557", account="8830412675", phone="(555) 555-0199")
    cedarline("cedarline-CC-0893.pdf", "CC-0893", "Dec 18, 2026", "Jan 17, 2027", "PO-1009", reception, "$600.00", "$48.00", "$648.00", event="Dec 17, 2026", account="1185-5309-47", routing="990 000 331")
    # Vendor check
    fernhill("fernhill-FS-0142.pdf")
    print(len(list(OUT.glob("*.pdf"))), "edge-case samples created")


if __name__ == "__main__":
    main()
