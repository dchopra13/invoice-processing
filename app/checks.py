"""The checks. Each takes what was read and our records, and returns a Result. Code decides; AI only suggests wording."""
import re
from dataclasses import asdict, dataclass, field
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from . import gemini
from .reading import LABELS, NUMBERS, REQUIRED, REQUIRED_ON_LINES

PASSED, REVIEW, NOT_RUN = "passed", "review", "not_run"
AP, RECORDS, PURCHASING = "AP team", "Vendor records team", "Purchasing team"
CENT = Decimal("0.01")

STEPS = [
    ("read", "Read the invoice"),
    ("vendor", "Check the vendor"),
    ("totals", "Check totals and tax"),
    ("repeat", "Check for a repeated invoice"),
    ("po", "Find the purchase order"),
    ("match", "Match against what's left"),
    ("recommend", "Recommend"),
]


@dataclass
class Result:
    status: str
    reason: str                     # a few words, used in lists
    finding: str                    # one plain sentence or two
    columns: tuple = ("On the invoice", "Our record")
    rows: list = field(default_factory=list)       # {label, invoice, record, result, tone}
    rule: str = ""
    question: str = ""
    owner: str = ""
    explained: list = field(default_factory=list)  # differences that are fine, and why
    marks: list = field(default_factory=list)      # places to highlight: {page, box, label}
    link: dict | None = None                       # {run, text}: a related invoice

    def as_dict(self):
        return asdict(self)


def money(value):
    return f"${value:,.2f}"


def qty(value):
    return f"{value:,.2f}".rstrip("0").rstrip(".")


def percent(rate):
    return qty(rate * 100) + "%"


def day(value):
    return f"{value.day} {value:%b %Y}"


def cents(value):
    return value.quantize(CENT, ROUND_HALF_UP)


def row(label, invoice, record, ok, good="Match", bad="Different"):
    return {"label": label, "invoice": invoice, "record": record, "result": good if ok else bad, "tone": "ok" if ok else "warn"}


def marks(*items):
    """Where values are printed. items are (field name, value) pairs."""
    return [{"page": v["page"], "box": v["box"], "label": LABELS[k]} for k, v in items if v["page"] and v["box"]]


def words(text):
    return " ".join(re.sub(r"[^a-z0-9]+", " ", (text or "").lower()).split())


def code(text):
    return re.sub(r"[^A-Z0-9]", "", (text or "").upper())


class Invoice:
    """Easy access to the reading. Numbers become Decimal, dates become date."""

    def __init__(self, reading):
        self.fields, self.lines = reading["fields"], reading["lines"]

    def get(self, key):
        value = self.fields[key]["value"]
        if value is None:
            return None
        if key in NUMBERS:
            return Decimal(value)
        return date.fromisoformat(value) if key.endswith(("_date", "_start", "_end")) else value

    def rate(self):
        return None if self.get("tax_rate") is None else self.get("tax_rate") / 100

    def line(self, i, key):
        value = self.lines[i][key]["value"]
        return Decimal(value) if value is not None and key in NUMBERS else value

    def lines_complete(self):
        return bool(self.lines) and all(line[k]["value"] is not None for line in self.lines for k in REQUIRED_ON_LINES)

    def includes_tax(self):
        return self.get("prices_include_tax") == "yes"

    def marks(self, *keys):
        return marks(*((k, self.fields[k]) for k in keys))

    def line_marks(self, *keys):
        return marks(*((k, line[k]) for line in self.lines for k in keys))


def check_reading(inv, page_count, is_scan):
    missing = [k for k in REQUIRED if inv.get(k) is None]
    rows = []
    for key, item in inv.fields.items():
        if item["value"] is None and not item["note"] and key not in REQUIRED + ["po_number", "vendor_tax_id"]:
            continue  # optional and simply not printed
        shown = _shown(key, inv, item)
        if item["value"] is None:
            result, tone = ("Unclear" if item["note"] else "Missing"), "warn"
        else:
            result, tone = ("Read from scan", "ok") if is_scan else (("Found in PDF", "ok") if item.get("confirmed") else ("Read by AI", "ok"))
        where = f"Page {item['page']}" if item["page"] and item["value"] else ""
        rows.append({"label": LABELS[key], "invoice": shown, "record": ". ".join(x for x in (where, item["note"]) if x), "result": result, "tone": tone})
    bad_lines = [i + 1 for i, line in enumerate(inv.lines) if any(line[k]["value"] is None for k in REQUIRED_ON_LINES)]
    for i, line in enumerate(inv.lines):
        ok = i + 1 not in bad_lines
        parts = [line[k]["value"] or "?" for k in ("quantity", "unit_price", "line_total")]
        text = f"{line['description']['value'] or '?'}: {parts[0]} at ${parts[1]}, ${parts[2]}"
        rows.append({"label": f"Line {i + 1}", "invoice": text, "record": f"Page {line['description']['page'] or '?'}",
                     "result": "Read" if ok else "Unclear", "tone": "ok" if ok else "warn"})
    problems = [LABELS[k].lower() for k in missing]
    problems += ["billed items"] if not inv.lines else [f"line {n}" for n in bad_lines]
    pages = f"{page_count} page{'s' if page_count > 1 else ''}"
    common = dict(columns=("Read as", "Where"), rows=rows,
                  rule="Values must be printed clearly on the invoice. Missing or unclear values stay blank.",
                  marks=inv.marks("vendor_name", "vendor_tax_id", "invoice_number", "invoice_date", "po_number", "subtotal", "tax_amount", "total"))
    if problems:
        listed = _listed(problems)
        return Result(REVIEW, f"Missing or unclear: {listed}", f"Missing or unclear, so left blank: {listed}.",
                      question=f"Can the vendor confirm these details or send a clearer copy: {listed}?", owner=AP, **common)
    count = len(inv.lines)
    return Result(PASSED, "The invoice is complete", f"Found the details we need and {count} billed line{'s' if count > 1 else ''} on "
                  f"{pages}{', from a scan' if is_scan else ''}.", **common)


def _shown(key, inv, item):
    if item["value"] is None:
        return "Blank"
    if key == "tax_rate":
        return percent(inv.rate())
    if key in NUMBERS:
        return money(inv.get(key))
    if key.endswith(("_date", "_start", "_end")):
        return day(inv.get(key))
    if key == "bank_account_number":
        return "Ending " + item["value"][-4:]
    return item["value"].capitalize() if key == "prices_include_tax" else item["value"]


def _listed(items):
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


def check_vendor(inv, vendors):
    """Returns (Result, vendor or None)."""
    name, tax_id = inv.get("vendor_name"), inv.get("vendor_tax_id")
    rule = "The vendor must be approved. If the name is worded differently, the tax ID must match our record."
    common = dict(rule=rule, marks=inv.marks("vendor_name", "vendor_tax_id"), owner=RECORDS)
    if not name:
        return Result(NOT_RUN, "Vendor not checked", "We couldn't read the vendor's name, so this check didn't run."), None
    by_name = next((v for v in vendors if words(v["name"]) == words(name)), None)
    by_tax = next((v for v in vendors if tax_id and code(v["tax_id"]) == code(tax_id)), None)
    vendor = by_name or by_tax
    if not vendor:
        return Result(REVIEW, "The vendor isn't in our records", f"No vendor matches the name {name} or its tax ID.",
                      rows=[row("Name", name, "No match", False), row("Tax ID", tax_id or "Not shown", "No match", False)],
                      question=f"Is {name} a vendor we should be paying? If so, please add them to the vendor records.", **common), None
    rows = [row("Name", name, vendor["name"], bool(by_name), bad="Worded differently"),
            row("Tax ID", tax_id or "Not shown", vendor["tax_id"], by_tax is vendor, bad="Different" if tax_id else "Not shown"),
            row("Approved vendor", "", vendor["approval_status"].replace("_", " ").capitalize(), vendor["approval_status"] == "approved", "Yes", "No")]
    if tax_id and by_tax is not vendor:
        return Result(REVIEW, "The vendor's tax ID doesn't match", f"The name is {vendor['name']}, but the tax ID on the invoice isn't the one we hold.",
                      rows=rows, question=f"Is {tax_id} a genuine tax ID for {vendor['name']}? Our record says {vendor['tax_id']}.", **common), None
    if vendor["approval_status"] != "approved":
        return Result(REVIEW, "The vendor isn't approved", f"{vendor['name']} is in our records but isn't approved.",
                      rows=rows, question=f"Should {vendor['name']} be approved before we process this invoice?", **common), vendor
    common.pop("owner")
    if by_name:
        ending = "Name and tax ID match our records." if tax_id else "The name matches our records. No tax ID is shown."
        return Result(PASSED, "The vendor is approved", f"{vendor['name']} is approved. {ending}", rows=rows, **common), vendor
    rows[0].update(result="Explained", tone="note")
    return Result(PASSED, "The vendor is approved", f"The name is worded differently, but the tax ID proves this is {vendor['name']}.", rows=rows,
                  explained=[f"The invoice says \"{name}\" and we have \"{vendor['name']}\". The tax ID, {vendor['tax_id']}, is the same."], **common), vendor


def check_totals(inv):
    """Returns (Result, net amount before tax or None)."""
    tax, total, subtotal, rate = inv.get("tax_amount"), inv.get("total"), inv.get("subtotal"), inv.rate()
    if not inv.lines_complete() or tax is None or total is None:
        return Result(NOT_RUN, "Totals not checked", "Some amounts couldn't be read, so this check didn't run."), None
    products = [(inv.line(i, "quantity") * inv.line(i, "unit_price"), inv.line(i, "line_total")) for i in range(len(inv.lines))]
    wrong = [i for i, (worked_out, shown) in enumerate(products) if cents(worked_out) != shown]
    lines_total = sum(shown for _, shown in products)
    rows = [row(f"Line {i + 1}: quantity × price", money(products[i][1]), money(products[i][0]), False) for i in wrong]
    if not wrong:
        rows.append(row("Quantity × price, every line", f"{len(products)} line{'s' if len(products) > 1 else ''}", "All agree", True))
    explained = []
    if inv.includes_tax():
        net = total - tax
        rows.append(row("Lines added up, tax included", money(total), money(lines_total), lines_total == total))
        if subtotal is not None:
            rows.append(row("Total less tax", money(subtotal), money(net), subtotal == net))
        if rate is not None:
            within = cents(total - total / (1 + rate))
            rows.append(row(f"Tax inside the total, at {percent(rate)}", money(tax), money(within), within == tax))
        explained.append(f"The prices include tax. Taking off {money(tax)} tax leaves {money(net)}, which we compare with the PO.")
    else:
        net = subtotal if subtotal is not None else lines_total
        if subtotal is not None:
            rows.append(row("Lines added up", money(subtotal), money(lines_total), lines_total == subtotal))
        if rate is not None:
            rows.append(row(f"Tax at {percent(rate)}", money(tax), money(cents(net * rate)), cents(net * rate) == tax))
        rows.append(row("Total due", money(total), money(net + tax), net + tax == total))
    common = dict(columns=("On the invoice", "Worked out"), rows=rows, marks=inv.marks("subtotal", "tax_amount", "total"),
                  rule="Lines, tax and total must agree to the cent, using the invoice's own tax rate. We compare that rate with our PO once we've found it.")
    if total <= 0 or any(r["tone"] == "warn" for r in rows):
        return Result(REVIEW, "The amounts don't add up", "At least one amount on the invoice doesn't agree with our calculation.",
                      question="Can the vendor explain the difference or send a corrected invoice?", owner=AP, **common), None
    how = f"{money(total)} includes {money(tax)} tax, leaving {money(net)}." if inv.includes_tax() else f"{money(net)} plus {money(tax)} tax is {money(total)}."
    return Result(PASSED, "The amounts add up", how, explained=explained, **common), net


REPEAT_RULE = "A vendor can use an invoice number only once. Rejected invoices don't count."


def check_repeat(inv, vendor, earlier):
    """earlier is the first other invoice with the same vendor and number, or None."""
    number = inv.get("invoice_number")
    if not number or not vendor:
        what = "the invoice number" if not number else "who the vendor is"
        return Result(NOT_RUN, "Repeats not checked", f"We don't know {what}, so this check didn't run.")
    common = dict(rule=REPEAT_RULE, marks=inv.marks("invoice_number"), columns=("On the invoice", "Earlier invoices"))
    if not earlier:
        return Result(PASSED, "It hasn't been billed before", f"No earlier {vendor['name']} invoice uses {number}.",
                      rows=[row("Invoice number", number, "None with this number", True, "New")], **common)
    states = {"approved": "was approved", "running": "is being checked", "ready": "is waiting for a decision", "needs_review": "is waiting for review"}
    found = f"{day(earlier['created_at'])}, {earlier['file_name']}"
    ask = ("Is this a second copy? If so, reject it." if earlier["state"] == "approved" else
           "Is this a second copy? If so, reject it. If it replaces the earlier one, reject the earlier one, then check this again.")
    return Result(REVIEW, "This invoice number was already used", f"{number} from {vendor['name']} was uploaded before and {states[earlier['state']]}.",
                  rows=[row("Invoice number", number, found, False, bad="Already used")], question=ask, owner=AP,
                  link={"run": earlier["id"], "text": "Open the earlier invoice"}, **common)


def check_po(inv, vendor, order):
    """order is the PO with the number on the invoice, or None."""
    number = inv.get("po_number")
    common = dict(rule="The PO must exist, be open and belong to this vendor.", marks=inv.marks("po_number"))
    if not number:
        return Result(REVIEW, "The invoice doesn't show a PO number", "There's no clear PO number on the invoice.",
                      rows=[row("PO number", "Blank", "", False, bad="Missing")], question="Which purchase order is this invoice for?", owner=PURCHASING, **common)
    if not order:
        return Result(REVIEW, f"{number} isn't in our records", f"We have no purchase order numbered {number}.",
                      rows=[row("PO number", number, "No match", False)], question=f"What is the right PO number for this invoice? It shows {number}.", owner=PURCHASING, **common)
    if not vendor:
        return Result(NOT_RUN, "PO not checked", f"{order['po_number']} exists, but we can't confirm it belongs to this vendor until the vendor is confirmed.")
    same_vendor, is_open = order["vendor_id"] == vendor["vendor_id"], order["status"] == "open"
    rows = [row("PO number", number, order["po_number"], True), row("Vendor", vendor["name"], order["vendor_name"], same_vendor),
            row("PO status", "", order["status"].capitalize(), is_open, "Open", "Not open")]
    if not same_vendor:
        return Result(REVIEW, f"{order['po_number']} belongs to another vendor", f"{order['po_number']} was raised for {order['vendor_name']}, not {vendor['name']}.",
                      rows=rows, question=f"Which purchase order should {vendor['name']} be billing?", owner=order["owner_name"], **common)
    if not is_open:
        return Result(REVIEW, f"{order['po_number']} is closed", f"{order['po_number']} is closed, so it can't take another invoice.",
                      rows=rows, question=f"Should this invoice go against a different PO, or should {order['po_number']} be reopened?", owner=order["owner_name"], **common)
    return Result(PASSED, f"{order['po_number']} is open", f"{order['po_number']} is open and was raised for {vendor['name']}.", rows=rows, **common)


def check_match(inv, order, net, suggest=gemini.match_wording):
    """Returns (Result, [{line_number, quantity}] or None). suggest asks AI about wording only."""
    if not order or net is None:
        what = "the purchase order" if not order else "the invoice amounts"
        return Result(NOT_RUN, "Items not matched", f"We couldn't confirm {what}, so this check didn't run."), None
    po_lines = {line["line_number"]: line for line in order["lines"]}
    pairs, suggested = {}, {}  # invoice line index: PO line number, AI's reason
    for i in range(len(inv.lines)):
        same = [n for n, line in po_lines.items() if words(line["description"]) == words(inv.line(i, "description")) and n not in pairs.values()]
        if len(same) == 1:
            pairs[i] = same[0]
    unmatched = [i for i in range(len(inv.lines)) if i not in pairs]
    free = {n: line["description"] for n, line in po_lines.items() if n not in pairs.values()}
    if unmatched and free:
        answer = suggest({i + 1: inv.line(i, "description") for i in unmatched}, free)
        for i in unmatched:
            if i + 1 in answer and answer[i + 1][0] not in pairs.values():
                pairs[i], suggested[i] = answer[i + 1]

    rate, rows, explained, problems = order["tax_rate"], [], [], []
    for i in range(len(inv.lines)):
        description, quantity, price = (inv.line(i, k) for k in ("description", "quantity", "unit_price"))
        shown = f"{description}: {qty(quantity)} at {money(price)}"
        if i not in pairs:
            rows.append(row(f"Line {i + 1}", shown, "No matching item", False, bad="Not on PO"))
            problems.append(f"\"{description}\" isn't on {order['po_number']}")
            continue
        line = po_lines[pairs[i]]
        left = line["quantity_ordered"] - line["quantity_billed"]
        agreed = cents(line["unit_price"] * (1 + rate)) if inv.includes_tax() else line["unit_price"]
        price_ok, quantity_ok = price == agreed, 0 < quantity <= left
        record = f"{line['description']}: {qty(left)} left at {money(line['unit_price'])}" + (f" ({money(agreed)} with tax)" if inv.includes_tax() else "")
        result = row(f"Line {i + 1}", shown, record, price_ok and quantity_ok, bad="Price differs" if not price_ok else "Too many")
        if i in suggested and price_ok and quantity_ok:
            result.update(result="Explained", tone="note")
            explained.append(f"\"{description}\" is our \"{line['description']}\". {suggested[i].rstrip('.')}. The price agrees.")
        rows.append(result)
        if not price_ok:
            problems.append(f"\"{description}\" is billed at {money(price)}, and the PO price is {money(agreed)}")
        elif not quantity_ok:
            problems.append(f"\"{description}\" bills {qty(quantity)}, and {qty(left)} are left on the PO")

    expected_net = sum((inv.line(i, "quantity") * po_lines[n]["unit_price"] for i, n in pairs.items()), Decimal(0))
    rows.append(row("Amount before tax", money(net), money(expected_net), net == expected_net))
    expected_tax = cents(net * rate)
    rows.append(row("Tax, at the PO's rate", money(inv.get("tax_amount")), f"{money(expected_tax)} at {percent(rate)}", expected_tax == inv.get("tax_amount")))
    if expected_tax != inv.get("tax_amount"):
        problems.append(f"the tax is {money(inv.get('tax_amount'))}, and the PO's {percent(rate)} rate gives {money(expected_tax)}")
    if net != expected_net and not problems:
        problems.append(f"the amount before tax is {money(net)}, and the PO prices give {money(expected_net)}")
    if inv.get("currency") != order["currency"]:
        rows.append(row("Currency", inv.get("currency") or "Blank", order["currency"], False))
        problems.append(f"the currency is {inv.get('currency') or 'unclear'}, and the PO is in {order['currency']}")
    start, end = inv.get("service_start"), inv.get("service_end")
    if start and end and order["service_start"]:
        inside = order["service_start"] <= start <= end <= order["service_end"]
        rows.append(row("Service period", f"{day(start)} to {day(end)}", f"{day(order['service_start'])} to {day(order['service_end'])}", inside, "Inside", "Outside"))
        if not inside:
            problems.append("the service period is outside the dates on the PO")

    common = dict(rows=rows, marks=inv.line_marks("description", "quantity", "unit_price") + inv.marks("service_start", "service_end"),
                  rule="Each item must be on the PO, at the PO price, within the quantity left. Tax must use the PO's rate. AI may suggest that two descriptions mean the same item, but the price and quantity must agree.")
    if problems:
        text = problems[0][0].upper() + problems[0][1:]
        more = f" There {'is' if len(problems) == 2 else 'are'} {len(problems) - 1} more difference{'s' if len(problems) > 2 else ''} below." if len(problems) > 1 else ""
        return Result(REVIEW, f"It doesn't match {order['po_number']}", f"{text}.{more}", question=f"{text}. Did you agree to this?", owner=order["owner_name"], **common), None

    billed = {n: inv.line(i, "quantity") for i, n in pairs.items()}
    left_after = {n: l["quantity_ordered"] - l["quantity_billed"] - billed.get(n, 0) for n, l in po_lines.items()}
    value_after = sum(left_after[n] * po_lines[n]["unit_price"] for n in po_lines)
    if value_after:
        remaining = _listed([f"{qty(q)} × {po_lines[n]['description']}" for n, q in left_after.items() if q])
        explained.append(f"This bills part of {order['po_number']}. After it, {remaining} will be left, worth {money(value_after)} before tax.")
    count = len(pairs)
    finding = f"{'The item is' if count == 1 else 'Both items are' if count == 2 else f'All {count} items are'} on {order['po_number']}, at the agreed price{'' if count == 1 else 's'} and within what's left."
    return Result(PASSED, f"It matches {order['po_number']}", finding, explained=explained, **common), \
        [{"line_number": n, "quantity": str(q)} for n, q in billed.items()]


def recommend(results):
    """results is {step key: Result as dict}. Approval needs every check to have passed; anything else needs review."""
    checks = [results.get(key) for key, _ in STEPS if key != "recommend"]
    passed = [c for c in checks if c and c["status"] == PASSED]
    rule = "We recommend approval only when every check passes. A person always makes the final decision."
    if len(passed) == len(checks):
        return Result(PASSED, "Ready to approve", f"All {len(checks)} checks passed.", rule=rule)
    first = next(c for c in checks if c and c["status"] == REVIEW)
    questions = sum(1 for c in checks if c and c["question"])
    return Result(REVIEW, first["reason"], f"{questions} question{'s need' if questions != 1 else ' needs'} an answer before this can be approved.", rule=rule)
