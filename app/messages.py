"""Draft messages for a reviewer to copy. The app never sends anything."""

VENDOR, OWNER = "vendor", "owner"
# Who each kind of problem should be raised with
WRITE_TO = {"not_invoice": VENDOR, "company": VENDOR, "totals": VENDOR, "lump_sum": VENDOR, "missing": VENDOR,
            "quantity": OWNER, "charge": OWNER, "price": OWNER, "match": OWNER, "po": VENDOR}
ASK = {
    "not_invoice": "If payment is due, please send us an invoice.",
    "company": "If it is meant for us, please send a corrected invoice in our name.",
    "totals": "Please check the figures and send a corrected invoice.",
    "lump_sum": "Please send an invoice that lists each item, its quantity and its price.",
    "missing": "Please send a complete invoice.",
    "po": "Please confirm which of our purchase orders this is for.",
    "quantity": "Did you agree to the extra items? We can't approve this invoice as it stands.",
    "charge": "Did you agree to this charge? Please confirm, and tell us why.",
    "price": "Did you agree to this price? Please confirm, and tell us why.",
    "match": "Can you confirm what was agreed?",
}


def draft(problem, run, vendor, order, company):
    """{to, subject, body} for one problem, or None if it shouldn't be handled by message."""
    kind = WRITE_TO.get(problem["code"])
    number = run["invoice_number"]
    if kind == OWNER and order:
        name, address = order["owner_name"].split()[0], order["owner_email"]
        subject = f"Question about {vendor['name'] if vendor else run['vendor_name']} invoice {number or ''} on {order['po_number']}".replace("  ", " ")
        opening = f"{vendor['name'] if vendor else run['vendor_name']} has sent us invoice {number or '(no number)'} for {order['po_number']}."
    elif kind == VENDOR:
        name, address = (vendor["name"], vendor["email"]) if vendor else (run["vendor_name"] or "there", "")
        subject = f"Your invoice {number}" if number else "Your recent invoice"
        if problem["code"] == "not_invoice":
            subject = "The document you sent us"
        opening = "Thank you for your " + (f"invoice {number}." if number and problem["code"] != "not_invoice" else "document." if problem["code"] == "not_invoice" else "recent invoice.")
    else:
        return None
    detail = problem["detail"].replace(" We don't choose between them.", "").replace(" We left them blank.", "").replace(" We left it blank.", "")
    if problem["code"] == "not_invoice":
        detail = problem["title"] + "."
    if problem["code"] == "lump_sum":
        detail = "It charges one amount without listing quantities or prices, so we can't check it against our order."
    body = f"Hello {name},\n\n{opening} We can't approve it yet.\n\n{detail}\n\n{ASK[problem['code']]}\n\nThank you,\nAccounts Payable, {company['name']}"
    return {"to": address, "subject": subject, "body": body}
