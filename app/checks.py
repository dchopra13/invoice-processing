"""The checks. Each takes what was read and our records, and returns a Result. Code decides; AI only suggests wording."""
import re
from dataclasses import asdict, dataclass, field
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from . import gemini
from .reading import LABELS, NUMBERS, REQUIRED, REQUIRED_ON_LINES

PASSED, REVIEW, NOT_RUN, ACCEPTED = "passed", "review", "not_run", "accepted"
AP, RECORDS, PURCHASING = "AP team", "Vendor records team", "Purchasing team"
CENT = Decimal("0.01")
PRICE_ALLOWANCE = Decimal("0.02")

STEPS = [
    ("read", "Read the invoice"),
    ("company", "Check who it's billed to"),
    ("vendor", "Check the vendor"),
    ("bank", "Check the bank details"),
    ("totals", "Check totals and tax"),
    ("po", "Find the purchase order"),
    ("match", "Match against what's left"),
    ("repeat", "Check for a repeated invoice"),
    ("recommend", "Recommend"),
]


# Most serious first. Decides which problem leads when an invoice has several.
SERIOUSNESS = ["not_invoice", "bank", "duplicate", "company", "vendor", "totals", "lump_sum", "missing", "quantity", "charge",
               "price", "match", "po"]


@dataclass
class Problem:
    """One reason an invoice is held. Each is shown, and resolved, on its own."""
    code: str                       # one of SERIOUSNESS
    title: str
    detail: str
    question: str
    owner: str
    next_step: str
    key: str                        # identifies this exact problem, amounts included
    action: str = ""                # how a reviewer may resolve it: accept, genuine, call, choose_po, or nothing
    visual: dict | None = None      # {type, ...}: how to picture the problem
    link: dict | None = None        # {run, text}: a related invoice
    resolution: dict | None = None  # {name, reason, details, at} once a reviewer has dealt with it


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
    problems: list = field(default_factory=list)
    visual: dict | None = None
    note: str = ""                                 # a small extra fact, such as which model read the invoice

    def as_dict(self):
        return asdict(self)


def held(problems, finding="", **common):
    """A Result for a check that found problems. The most serious one speaks for the check."""
    problems = by_seriousness(problems)
    first = problems[0]
    more = f" {len(problems) - 1} more problem{'s' if len(problems) > 2 else ''} below." if len(problems) > 1 else ""
    return Result(REVIEW, first.title, (finding or first.detail) + more, question=first.question, owner=first.owner,
                  link=first.link, problems=problems, **common)


def by_seriousness(problems):
    code_of = lambda p: p["code"] if isinstance(p, dict) else p.code
    return sorted(problems, key=lambda p: SERIOUSNESS.index(code_of(p)))


def settle(result, resolutions):
    """Apply what reviewers have already resolved. A check is accepted only when every one of its problems is."""
    for problem in result.problems:
        found = resolutions.get(problem.key)
        if found and problem.action and found["action"] == problem.action:
            problem.resolution = found
    if result.status == REVIEW and result.problems and all(p.resolution for p in result.problems):
        result.status = ACCEPTED
    return result


def all_problems(results):
    """Every problem from every check, most serious first."""
    return by_seriousness([p for r in results.values() for p in (r or {}).get("problems", [])])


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
        self.fields, self.lines = reading["fields"], [dict(line) for line in reading["lines"]]
        self.document_type = reading.get("document_type")
        only_total = [i for i, line in enumerate(self.lines) if line["line_total"]["value"] is not None and
                      all(line[k]["value"] is None and not line[k]["note"] for k in ("quantity", "unit_price"))]
        # No line has a quantity and price: a lump sum. If only some lack them, those are single charges, such as a fee.
        self.lump_sum = (not self.lines or len(only_total) == len(self.lines)) and self.fields["total"]["value"] is not None
        if not self.lump_sum:
            for i in only_total:
                total = self.lines[i]["line_total"]
                self.lines[i].update(quantity={**total, "value": "1"}, unit_price=total)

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

    def lines_total(self):
        return sum((self.line(i, "line_total") or 0 for i in range(len(self.lines))), Decimal(0))

    def period(self):
        """(first day, last day) of the service, or None."""
        start, end = self.get("service_start"), self.get("service_end")
        return (start or end, end or start) if start or end else None

    def includes_tax(self):
        return self.get("prices_include_tax") == "yes"

    def marks(self, *keys):
        return marks(*((k, self.fields[k]) for k in keys))

    def line_marks(self, *keys):
        return marks(*((k, line[k]) for line in self.lines for k in keys))


# Words in a document's own title that show it isn't an invoice
OTHER_DOCUMENTS = {"quotation": r"\bquot(e|ation)\b|\bestimate\b", "statement": r"\bstatement\b", "receipt": r"\breceipt\b", "credit note": r"\bcredit (note|memo)\b",
                   "pro forma invoice": r"\bpro[ -]?forma\b", "purchase order": r"\bpurchase order\b", "delivery note": r"\b(delivery note|packing (slip|list))\b"}


def other_document(inv):
    """What this is if it isn't an invoice, or None. Needs both the AI's opinion and the printed title, so one mistake can't block a good invoice."""
    title = (inv.get("document_title") or "").lower()
    if inv.document_type in (None, "invoice"):
        return None
    found = next((name for name, words_ in OTHER_DOCUMENTS.items() if re.search(words_, title)), None)
    return None if "invoice" in title and found not in ("pro forma invoice", "credit note") else found


def check_reading(inv, page_count, is_scan):
    other = other_document(inv)
    if other:
        a = "an" if other[0] in "aeiou" else "a"
        return held([Problem("not_invoice", f"This is {a} {other}, not an invoice", f"Its title is \"{inv.get('document_title')}\". We stopped here, because {a} {other} isn't a request for payment.",
                             "Has the vendor sent an invoice for this?", AP, "Reject it and ask the vendor for an invoice, if one is due.", f"not_invoice:{other}",
                             visual={"type": "compare", "left": ["The document's title", inv.get("document_title")], "right": ["What we need", "Invoice"]})],
                    rule="Only an invoice asks for payment. We hold a document if both its title and the AI's reading say it's something else.",
                    marks=inv.marks("document_title"))
    missing = [k for k in REQUIRED if inv.get(k) is None]
    rows = []
    for key, item in inv.fields.items():
        if key == "document_title" or item["value"] is None and not item["note"] and key not in REQUIRED + ["po_number", "vendor_tax_id"]:
            continue  # optional and simply not printed
        shown = _shown(key, inv, item)
        if item["value"] is None:
            result, tone = ("Unclear" if item["note"] else "Missing"), "warn"
        else:
            result, tone = ("Read from scan", "ok") if is_scan else (("Found in PDF", "ok") if item.get("confirmed") else ("Read by AI", "ok"))
        where = f"Page {item['page']}" if item["page"] and item["value"] else ""
        rows.append({"label": LABELS[key], "invoice": shown, "record": ". ".join(x for x in (where, item["note"]) if x), "result": result, "tone": tone})
    bad_lines = [] if inv.lump_sum else [i + 1 for i, line in enumerate(inv.lines) if any(line[k]["value"] is None for k in REQUIRED_ON_LINES)]
    for i, line in enumerate(inv.lines):
        ok = i + 1 not in bad_lines
        parts = [line[k]["value"] or "?" for k in ("quantity", "unit_price", "line_total")]
        text = f"{line['description']['value'] or '?'}: " + (f"${parts[2]}" if inv.lump_sum else f"{parts[0]} at ${parts[1]}, ${parts[2]}")
        rows.append({"label": f"Line {i + 1}", "invoice": text, "record": f"Page {line['description']['page'] or '?'}",
                     "result": "Read" if ok else "Unclear", "tone": "ok" if ok else "warn"})
    absent = [LABELS[k].lower() for k in missing if not inv.fields[k]["note"]]
    unclear = [LABELS[k].lower() for k in missing if inv.fields[k]["note"]] + [f"line {n}" for n in bad_lines]
    if not inv.lines and not inv.lump_sum:
        absent.append("billed items")
    pages = f"{page_count} page{'s' if page_count > 1 else ''}"
    common = dict(columns=("Read as", "Where"), rows=rows,
                  rule="Values must be printed clearly on the invoice. Missing or unclear values stay blank.",
                  marks=inv.marks("vendor_name", "vendor_tax_id", "invoice_number", "invoice_date", "po_number", "subtotal", "tax_amount", "total"))
    problems = []
    if absent:
        problems.append(Problem("missing", f"Missing: {_listed(absent)}", f"Not shown on the invoice: {_listed(absent)}. We left {'them' if len(absent) > 1 else 'it'} blank.",
                                f"Can the vendor confirm the {_listed(absent)}?", AP, "Reject it and ask the vendor for exactly what's missing.", f"missing:{_listed(absent)}",
                                visual={"type": "missing", "items": [x.capitalize() for x in absent]}))
    if unclear:
        problems.append(Problem("missing", f"Unclear: {_listed(unclear)}", f"Printed, but not clear enough to use: {_listed(unclear)}. We left {'them' if len(unclear) > 1 else 'it'} blank.",
                                f"Is there a clearer copy that shows the {_listed(unclear)}?", AP, "Upload a clearer copy, or reject it and ask the vendor for one.", f"unclear:{_listed(unclear)}",
                                visual={"type": "missing", "items": [x.capitalize() for x in unclear]}))
    if inv.lump_sum:
        amount = inv.get("subtotal") or inv.lines_total() or inv.get("total")
        problems.append(Problem("lump_sum", "One lump sum, with no items", f"The invoice charges {money(amount)} without quantities or prices, so we can't check what it's for.",
                                "What items, quantities and prices make up this amount?", AP, "Reject it and ask the vendor for a breakdown.", f"lump_sum:{amount}",
                                visual={"type": "lump", "amount": str(amount), "text": inv.line(0, "description") if inv.lines else ""}))
    if problems:
        return held(problems, **common)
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


COMPANY_TYPES = {"incorporated": "inc", "inc": "inc", "llc": "llc", "limited": "ltd", "ltd": "ltd", "corporation": "corp", "corp": "corp",
                 "company": "co", "co": "co", "plc": "plc", "lp": "lp", "llp": "llp"}


def same_company(printed, ours):
    """Compare company names only. Returns "same", "no_type" (such as a missing Inc.) or "different".

    Capitals, punctuation, & or and, and long or short company types don't matter. Anything set apart by a comma, line or dash,
    such as a department or address, is ignored. Any other extra word is a different company.
    """
    def parts(text):
        text = re.sub(r"\bL\.?\s?L\.?\s?C\b\.?", "LLC", text.replace("&", " and "), flags=re.I)
        pieces = [re.findall(r"[a-z0-9]+", piece.lower()) for piece in re.split(r"[,;:|()\n]|\s[-–—]\s", text)]
        return [[COMPANY_TYPES.get(w, w) for w in piece] for piece in pieces if piece]

    types = set(COMPANY_TYPES.values())
    own = [w for piece in parts(ours) for w in piece]
    core, own_type = [w for w in own if w not in types], next((w for w in own if w in types), None)
    pieces = parts(printed)
    for i, piece in enumerate(pieces):
        while piece and piece[0] in ("for", "to", "attn", "bill", "billed"):
            piece = piece[1:]
        if piece[:len(core)] != core:
            continue
        rest = piece[len(core):] or (pieces[i + 1][:1] if i + 1 < len(pieces) and pieces[i + 1][0] in types else [])
        if not rest:
            return "no_type" if own_type else "same"
        return "same" if rest == [own_type] else "different"
    return "different"


def check_company(inv, company):
    ours, printed = company["name"], inv.get("billed_to")
    common = dict(rule="The invoice must be billed to our company. Capitals, punctuation, \"&\" or \"and\", and \"Inc.\" or \"Incorporated\" don't matter. Any other difference does.",
                  marks=inv.marks("billed_to"))
    if not printed:
        return held([Problem("company", "It doesn't say who it's billed to", "We couldn't find a customer name on the invoice.", f"Was this meant for {ours}?", AP,
                             "Reject it and ask for an invoice in our name.", "company:none", visual={"type": "compare", "left": ["Billed to", "Not shown"], "right": ["Our company", ours]})],
                    rows=[row("Billed to", "Not shown", ours, False, bad="Missing")], **common)
    verdict = same_company(printed, ours)
    if verdict == "different":
        return held([Problem("company", "It's billed to a different company", f"The invoice is for {printed.rstrip('.')}, and we are {ours.rstrip('.')}.", f"Should {printed} receive this, or did the vendor use the wrong name?", AP,
                             f"Reject it and ask for an invoice billed to {ours}, if it's ours.", f"company:{words(printed)}",
                             visual={"type": "compare", "left": ["Billed to", printed], "right": ["Our company", ours]})],
                    rows=[row("Billed to", printed, ours, False)], **common)
    same_letters = words(printed.replace("&", " and ")) == words(ours.replace("&", " and "))
    explained = [] if same_letters else [f"The invoice says \"{printed}\". That's {ours}, " + ("without the company type." if verdict == "no_type" else "written differently.")]
    line = row("Billed to", printed, ours, True)
    if explained:
        line.update(result="Explained", tone="note")
    return Result(PASSED, "It's billed to us", f"The invoice is billed to {ours.rstrip('.')}.", rows=[line], explained=explained, **common)


def check_vendor(inv, vendors):
    """Returns (Result, vendor or None)."""
    name, tax_id = inv.get("vendor_name"), inv.get("vendor_tax_id")
    rule = "The vendor must be approved. If the name is worded differently, the tax ID must match our record."
    common = dict(rule=rule, marks=inv.marks("vendor_name", "vendor_tax_id"))
    hold = lambda title, detail, question, left, right: Problem(
        "vendor", title, detail, question, RECORDS, "Ask the vendor records team, then check this invoice again.", f"vendor:{name}:{tax_id}",
        visual={"type": "compare", "left": left, "right": right})
    if not name:
        return Result(NOT_RUN, "Vendor not checked", "We couldn't read the vendor's name, so this check didn't run."), None
    by_name = next((v for v in vendors if words(v["name"]) == words(name)), None)
    by_tax = next((v for v in vendors if tax_id and code(v["tax_id"]) == code(tax_id)), None)
    vendor = by_name or by_tax
    if not vendor:
        return held([hold("The vendor isn't in our records", f"No vendor matches the name {name} or its tax ID.",
                          f"Is {name} a vendor we should be paying? If so, please add them to the vendor records.",
                          ["On the invoice", name], ["Our vendor records", "No match"])],
                    rows=[row("Name", name, "No match", False), row("Tax ID", tax_id or "Not shown", "No match", False)], **common), None
    rows = [row("Name", name, vendor["name"], bool(by_name), bad="Worded differently"),
            row("Tax ID", tax_id or "Not shown", vendor["tax_id"], by_tax is vendor, bad="Different" if tax_id else "Not shown"),
            row("Approved vendor", "", vendor["approval_status"].replace("_", " ").capitalize(), vendor["approval_status"] == "approved", "Yes", "No")]
    if tax_id and by_tax is not vendor:
        return held([hold("The vendor's tax ID doesn't match", f"The name is {vendor['name']}, but the tax ID on the invoice isn't the one we hold.",
                          f"Is {tax_id} a genuine tax ID for {vendor['name']}? Our record says {vendor['tax_id']}.",
                          ["Tax ID on the invoice", tax_id], ["Tax ID we hold", vendor["tax_id"]])], rows=rows, **common), None
    if vendor["approval_status"] != "approved":
        return held([hold("The vendor isn't approved yet", f"{vendor['name']} is in our records, but its status is {vendor['approval_status'].replace('_', ' ')}.",
                          f"Should {vendor['name']} be approved before we process this invoice?",
                          ["Vendor status", vendor["approval_status"].replace("_", " ").capitalize()], ["Needed", "Approved"])], rows=rows, **common), vendor
    if by_name:
        ending = "Name and tax ID match our records." if tax_id else "The name matches our records. No tax ID is shown."
        return Result(PASSED, "The vendor is approved", f"{vendor['name']} is approved. {ending}", rows=rows, **common), vendor
    rows[0].update(result="Explained", tone="note")
    return Result(PASSED, "The vendor is approved", f"The name is worded differently, but the tax ID proves this is {vendor['name']}.", rows=rows,
                  explained=[f"The invoice says \"{name}\" and we have \"{vendor['name']}\". The tax ID, {vendor['tax_id']}, is the same."], **common), vendor


def tax_check(inv, net, rate):
    """Returns (expected tax, whether the printed tax is acceptable). One cent out is rounding, as is tax worked out line by line."""
    tax, expected = inv.get("tax_amount"), cents(net * rate)
    line_by_line = None if inv.includes_tax() else sum((cents((inv.line(i, "line_total") or 0) * rate) for i in range(len(inv.lines))), Decimal(0))
    return expected, abs(tax - expected) <= CENT or tax == line_by_line


def check_totals(inv):
    """Returns (Result, amount before tax or None). If the amounts disagree, the PO match uses what the lines add up to."""
    tax, total, subtotal, rate = inv.get("tax_amount"), inv.get("total"), inv.get("subtotal"), inv.rate()
    if not (inv.lines_complete() or inv.lump_sum) or tax is None or total is None:
        net = inv.lines_total() if inv.lines_complete() and not inv.includes_tax() else None
        return Result(NOT_RUN, "Totals not checked", "Some amounts couldn't be read, so this check didn't run."), net
    products = [] if inv.lump_sum else [(inv.line(i, "quantity") * inv.line(i, "unit_price"), inv.line(i, "line_total")) for i in range(len(inv.lines))]
    wrong = [i for i, (worked_out, shown) in enumerate(products) if cents(worked_out) != shown]
    lines_total = inv.lines_total() if inv.lines else subtotal if subtotal is not None else total - tax
    rows = [row(f"Line {i + 1}: quantity × price", money(products[i][1]), money(products[i][0]), False) for i in wrong]
    if products and not wrong:
        rows.append(row("Quantity × price, every line", f"{len(products)} line{'s' if len(products) > 1 else ''}", "All agree", True))
    explained = []

    def tax_row(label, expected, ok):
        line = row(label, money(tax), money(expected), ok)
        if ok and tax != expected:
            gap = abs(tax - expected)
            line.update(result="Rounding", tone="note")
            explained.append(f"The tax is {'one cent' if gap == CENT else money(gap)} different from {percent(rate)} of the total before tax. That's normal rounding, not an error.")
        return line

    if inv.includes_tax():
        net, added = total - tax, lines_total
        rows.append(row("Lines added up, tax included", money(total), money(lines_total), lines_total == total))
        if subtotal is not None:
            rows.append(row("Total less tax", money(subtotal), money(net), subtotal == net))
        if rate is not None:
            within = cents(total - total / (1 + rate))
            rows.append(tax_row(f"Tax inside the total, at {percent(rate)}", within, abs(within - tax) <= CENT))
        explained.append(f"The prices include tax. Taking off {money(tax)} tax leaves {money(net)}, which we compare with the PO.")
    else:
        net = subtotal if subtotal is not None else lines_total
        added = lines_total + tax
        if subtotal is not None:
            rows.append(row("Lines added up", money(subtotal), money(lines_total), lines_total == subtotal))
        if rate is not None:
            rows.append(tax_row(f"Tax at {percent(rate)}", *tax_check(inv, net, rate)))
        rows.append(row("Total due", money(total), money(net + tax), net + tax == total))
    common = dict(columns=("On the invoice", "Worked out"), rows=rows, marks=inv.marks("subtotal", "tax_amount", "total"),
                  rule="Lines, tax and total must agree, using the invoice's own tax rate. Tax may be a cent out from rounding. Subtotal plus tax must equal the total exactly. We compare the rate with our PO once we've found it.")
    if total <= 0 or any(r["tone"] == "warn" for r in rows):
        gap = total - added
        if gap and not wrong:
            title = f"The printed total is {money(abs(gap))} too {'high' if gap > 0 else 'low'} for its own lines"
            detail = f"The lines and tax add up to {money(added)}, but the printed total is {money(total)}. We don't choose between them."
        else:
            title, detail = "The amounts don't add up", "At least one amount on the invoice doesn't agree with our calculation. We don't choose between them."
        steps = [[inv.line(i, "description"), str(products[i][0] if products else inv.line(i, "line_total")), i in wrong] for i in range(len(inv.lines))]
        visual = {"type": "breakdown", "lines": steps, "lines_total": str(lines_total), "tax": None if inv.includes_tax() else str(tax), "added": str(added), "printed": str(total), "gap": str(gap)}
        return held([Problem("totals", title, detail, "Which amount is right, and can the vendor send a corrected invoice?", AP, "Reject it and ask for a corrected invoice.",
                             f"totals:{subtotal}:{tax}:{total}", visual=visual)], **common), None if inv.includes_tax() else lines_total
    how = f"{money(total)} includes {money(tax)} tax, leaving {money(net)}." if inv.includes_tax() else f"{money(net)} plus {money(tax)} tax is {money(total)}."
    return Result(PASSED, "The amounts add up", how, explained=explained, **common), net


def digits(text):
    return re.sub(r"\D", "", text or "")


def digits_apart(a, b):
    """How many single-digit changes turn one number into the other (added, dropped or replaced)."""
    row_ = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        row_, last = [i], row_
        for j, y in enumerate(b, 1):
            row_.append(min(last[j] + 1, row_[-1] + 1, last[j - 1] + (x != y)))
    return row_[-1]


def check_bank(inv, vendor, is_scan):
    """Compare routing and account digits with our record. Never changes the record."""
    common = dict(rule="The routing and account numbers must match our vendor file. Spaces and dashes don't matter. We never update the vendor file from an invoice.",
                  marks=inv.marks("bank_name", "bank_routing_number", "bank_account_number"))
    if not vendor:
        return Result(NOT_RUN, "Bank details not checked", "We can't confirm who the vendor is, so there's no record to compare with.")
    parts = [("bank_routing_number", "Routing number", vendor["bank_routing_number"]), ("bank_account_number", "Account number", vendor["bank_account_number"])]
    shown = {k: digits(inv.get(k)) for k, _, _ in parts}
    if not any(shown.values()) and not any(inv.fields[k]["note"] for k in shown):
        return Result(PASSED, "No bank details to check", "The invoice doesn't show bank details, so payment should use the account we already hold.",
                      rows=[row("Bank details", "Not shown", f"Account ending {vendor['bank_account_number'][-4:]}", True, good="Use ours")],
                      explained=["No bank details are printed. Payment should use the account in our vendor file."], **common)
    rows, table, different, apart = [], [["Bank", inv.get("bank_name") or "Not shown", vendor["bank_name"], words(inv.get("bank_name")) == words(vendor["bank_name"])]], [], 0
    for key, label, ours in parts:
        printed = inv.get(key)
        same = shown[key] == digits(ours)
        rows.append(row(label, f"Ending {shown[key][-4:]}" if printed else "Unclear" if inv.fields[key]["note"] else "Not shown", f"Ending {ours[-4:]}", same, bad="Different" if printed else "Unclear"))
        table.append([label, printed or ("Unclear" if inv.fields[key]["note"] else "Not shown"), ours, same])
        if not same:
            different.append(key)
            apart += digits_apart(shown[key], digits(ours))
    if not different:
        return Result(PASSED, "The bank details match", "The routing and account numbers match our vendor file.", rows=rows, **common)
    misread = is_scan and apart <= 2
    title = "The bank details may have been misread" if misread else "The bank details aren't the ones we hold"
    detail = (f"Only {apart} digit{'s differ' if apart > 1 else ' differs'} from our record, and this is a scan, so it may be a misreading. Compare the close-up with our record. We still hold it, because a changed account is a common fraud."
              if misread else f"This invoice asks for payment to a different account from the one in our file for {vendor['name']}. This is a common sign of fraud.")
    step = f"Call {vendor['name']} on {vendor['phone']}, the number in our vendor file. Don't use a number or email from the invoice."
    phone = inv.get("vendor_phone")
    visual = {"type": "bank", "rows": table, "phone": vendor["phone"], "invoice_phone": phone if phone and digits(phone) != digits(vendor["phone"]) else None,
              "close_ups": [k for k in different if inv.fields[k]["box"]] if is_scan else []}
    return held([Problem("bank", title, detail, f"Did {vendor['name']} really change its bank details?", AP, step, f"bank:{shown['bank_routing_number']}:{shown['bank_account_number']}", action="call", visual=visual)],
                rows=rows, **common)


LOOKALIKES = str.maketrans("OQILSBZG", "00115826")
REPEAT_RULE = ("A vendor can use an invoice number only once. We also look for the same thing billed under another number: the same PO item for overlapping dates, or, "
               "without service dates, the same items and total with the same date or a nearly identical number. Rejected invoices don't count.")


def number_key(text):
    """An invoice number without punctuation, treating characters that are easily confused as the same."""
    return code(text).translate(LOOKALIKES)


def items_of(inv, order, bill):
    """What an invoice bills, for comparing with others: by PO item where known, and always by wording."""
    by_words = {}
    for i in range(len(inv.lines)):
        name = words(inv.line(i, "description"))
        by_words[name] = str(Decimal(by_words.get(name, "0")) + (inv.line(i, "quantity") or 0))
    by_po = {f"{order['po_number']}#{line['line_number']}": str(Decimal(line["quantity"])) for line in bill["lines"]} if order and bill else {}
    return {"po": by_po, "words": by_words}


def _same_items(a, b):
    kind = "po" if a["po"] and b["po"] else "words"
    number = lambda items: {k: Decimal(v) for k, v in items[kind].items()}
    return bool(a[kind]) and number(a) == number(b)


def _share_an_item(a, b):
    return bool(a["po"].keys() & b["po"].keys()) if a["po"] and b["po"] else bool(a["words"].keys() & b["words"].keys())


def compare_invoices(inv, items, other_inv, other_items):
    """Returns "exact", "number", "near", "similar" or None. Looks at what the invoices say, never at the files."""
    mine, theirs = number_key(inv.get("invoice_number")), number_key(other_inv.get("invoice_number"))
    period, other_period = inv.period(), other_inv.period()
    same_date = inv.get("invoice_date") is not None and inv.get("invoice_date") == other_inv.get("invoice_date")
    same_bill = _same_items(items, other_items) and inv.get("total") is not None and inv.get("total") == other_inv.get("total")
    if mine and mine == theirs:
        return "exact" if same_bill and (period == other_period if period and other_period else same_date) else "number"
    if period and other_period:
        overlap = period[0] <= other_period[1] and other_period[0] <= period[1]
        return "near" if overlap and _share_an_item(items, other_items) else None
    if same_bill:
        short, long = sorted((mine, theirs), key=len)
        suffix = bool(short) and long.startswith(short) and len(long) - len(short) <= 2
        return "near" if same_date or suffix else "similar"
    return None


def _changed(a, b):
    """Split a into [text, changed] pieces, comparing it with b position by position."""
    pieces = []
    for i, ch in enumerate(a):
        changed = i >= len(b) or b[i] != ch
        if pieces and pieces[-1][1] == changed:
            pieces[-1][0] += ch
        else:
            pieces.append([ch, changed])
    return pieces


def _side_by_side(inv, other):
    span = lambda i: "Not shown" if not i.period() else day(i.period()[0]) if i.period()[0] == i.period()[1] else f"{day(i.period()[0])} to {day(i.period()[1])}"
    listed = lambda i: "; ".join(f"{qty(i.line(n, 'quantity') or 0)} × {i.line(n, 'description')}" for n in range(len(i.lines))) or "No items"
    date_ = lambda i: day(i.get("invoice_date")) if i.get("invoice_date") else "Not shown"
    total = lambda i: money(i.get("total")) if i.get("total") is not None else "Not shown"
    theirs = other["inv"]
    number, other_number = inv.get("invoice_number") or "Not shown", theirs.get("invoice_number") or "Not shown"
    rows = [["Invoice number", _changed(number, other_number), _changed(other_number, number), number == other_number]]
    for label, read in (("Invoice date", date_), ("Service dates", span), ("Items", listed), ("Total", total), ("PO number", lambda i: i.get("po_number") or "Not shown")):
        rows.append([label, [[read(inv), False]], [[read(theirs), False]], read(inv) == read(theirs)])
    return {"type": "side_by_side", "other": other["id"], "other_state": other["state"], "other_date": day(other["created_at"]), "rows": rows, "same": sum(x[3] for x in rows), "changed": [x[0] for x in rows if not x[3]]}


def check_repeat(inv, vendor, others, items):
    """others are this vendor's other invoices, as {id, state, created_at, inv, items}: approved ones, and earlier ones still waiting."""
    number = inv.get("invoice_number")
    if not vendor:
        return Result(NOT_RUN, "Repeats not checked", "We don't know who the vendor is, so this check didn't run.")
    common = dict(rule=REPEAT_RULE, marks=inv.marks("invoice_number", "invoice_date", "service_start", "service_end", "total"), columns=("On the invoice", "Earlier invoices"))
    states = {"approved": "was approved", "ready": "is waiting for a decision", "needs_review": "is waiting for review"}
    problems, rows, explained = [], [], []
    for other in others:
        kind = compare_invoices(inv, items, other["inv"], other["items"])
        theirs = other["inv"].get("invoice_number") or "an invoice with no number"
        if kind == "similar":
            explained.append(f"It bills the same items and total as {theirs}, but the number and date are both different, so we treat it as a separate invoice.")
        if kind in (None, "similar"):
            continue
        approved, what = other["state"] == "approved", states[other["state"]]
        link, visual = {"run": other["id"], "text": "Open the earlier invoice"}, _side_by_side(inv, other)
        key = f"duplicate:{other['id']}:{number}:{inv.get('total')}"
        if kind in ("exact", "number"):
            detail = f"{theirs} from {vendor['name']} was uploaded before and {what}."
            detail += " The items, dates and total are the same too, so this is a copy." if kind == "exact" else f" But the {_listed([x.lower() for x in visual['changed']] or ['wording'])} {'is' if len(visual['changed']) < 2 else 'are'} different."
            if kind == "exact":
                ask = "Is there any reason this isn't just a second copy?" if approved else "Which of the two copies should we keep?"
                step = "Reject it. A copy of an approved invoice can't be approved." if approved else "Reject the extra copy. If this one should replace the earlier one, reject the earlier one, then check this again."
            else:
                ask, step = f"Did {vendor['name']} use the same number twice by mistake?", "Compare the two. If this is a separate bill, mark it as genuine with a reason. If not, reject it."
            problems.append(Problem("duplicate", "This invoice number was already used", detail, ask, AP, step, key, action="genuine" if kind == "number" else "", visual=visual, link=link))
            rows.append(row("Invoice number", number, f"{day(other['created_at'])}, {what}", False, bad="Already used"))
        else:
            overlap = inv.period() and other["inv"].period()
            detail = f"It has a different number from {theirs}, which {what}, but " + ("bills the same item for overlapping dates." if overlap else "bills the same items for the same total.")
            problems.append(Problem("duplicate", f"This looks like {theirs} again", detail, f"Is this a separate bill, or {theirs} sent again with a different number?", AP,
                                    f"Compare the two and ask {vendor['name']}, using the contact details in our vendor file. If it's a separate bill, mark it as genuine with a reason. If not, reject it.", key, action="genuine", visual=visual, link=link))
            rows.append(row("Same thing billed", f"{number or 'No number'}", f"{theirs}, {what}", False, bad="Near match"))
    if number and not any(x["label"] == "Invoice number" for x in rows):
        rows.insert(0, row("Invoice number", number, "None with this number", True, "New"))
    if problems:
        # A match with an approved invoice is the real problem. Copies still waiting are only mentioned: each is compared again before its own approval.
        paid = [p for p in problems if p.visual["other_state"] == "approved"]
        if paid and len(paid) < len(problems):
            waiting = [next(o["inv"].get("invoice_number") or "one with no number" for o in others if o["id"] == p.visual["other"]) for p in problems if p not in paid]
            paid[0].detail += f" {_listed(waiting)}, still waiting, look{'s' if len(waiting) == 1 else ''} like the same bill too."
        problems = sorted(paid or problems, key=lambda p: p.action != "")
        return held(problems, rows=rows, **common)
    rows.append(row("Items, dates and total", "", "No close match", True, "New"))
    finding = f"No earlier {vendor['name']} invoice uses {number}." if number else f"No earlier {vendor['name']} invoice bills the same thing. There's no invoice number to compare."
    return Result(PASSED, "It hasn't been billed before", finding, rows=rows, explained=explained, **common)


class Wording:
    """Remembers AI's wording matches for one invoice, so checking again or choosing a PO doesn't ask twice."""

    def __init__(self, entries=None):
        self.entries = entries or []  # [{item, options, choice, reason}]

    def wrap(self, ask):
        def suggest(invoice_items, po_items):
            found, unknown = {}, {}
            for i, item in invoice_items.items():
                known = next((e for e in reversed(self.entries) if e["item"] == item and set(po_items.values()) <= set(e["options"])
                              and (e["choice"] is None or e["choice"] in po_items.values())), None)
                if known is None:
                    unknown[i] = item
                elif known["choice"]:
                    found[i] = (next(n for n, text in po_items.items() if text == known["choice"]), known["reason"])
            if unknown:
                answer = ask(unknown, po_items)
                for i, item in unknown.items():
                    line, reason = answer.get(i, (None, ""))
                    self.entries.append({"item": item, "options": list(po_items.values()), "choice": po_items.get(line), "reason": reason})
                    if line in po_items:
                        found[i] = (line, reason)
            return found
        return suggest


def pair_lines(inv, po_lines, suggest):
    """Match invoice lines to PO lines by wording. Returns ({invoice line: PO line}, {invoice line: AI's reason}).

    Identical wording comes first, and may appear on more than one invoice line. AI is asked only about what is left.
    """
    pairs, suggested = {}, {}
    for i in range(len(inv.lines)):
        same = [n for n, line in po_lines.items() if words(line["description"]) == words(inv.line(i, "description"))]
        unused = [n for n in same if n not in pairs.values()]
        if same:
            pairs[i] = next((n for n in unused if po_lines[n]["unit_price"] == inv.line(i, "unit_price")), (unused or same)[0])
    unmatched = [i for i in range(len(inv.lines)) if i not in pairs]
    free = {n: line["description"] for n, line in po_lines.items() if n not in pairs.values()}
    if unmatched and free and suggest:
        answer = suggest({i + 1: inv.line(i, "description") for i in unmatched}, free)
        for i in unmatched:
            if i + 1 in answer and answer[i + 1][0] not in pairs.values():
                pairs[i], suggested[i] = answer[i + 1]
    return pairs, suggested


def agreed_price(inv, line, rate):
    """The PO price as it should appear on this invoice, with tax added if the invoice's prices include it."""
    return cents(line["unit_price"] * (1 + rate)) if inv.includes_tax() else line["unit_price"]


def price_agrees(price, agreed, by_ai):
    """Within 2% of the PO price. If AI suggested the match, the price must be exact, because it is the proof."""
    return price == agreed if by_ai else abs(price - agreed) <= agreed * PRICE_ALLOWANCE


def fit(inv, order, suggest):
    """Why an open PO does or doesn't fit an invoice that has no PO number."""
    lines = {line["line_number"]: line for line in order["lines"]}
    pairs, suggested = pair_lines(inv, lines, suggest)
    reasons, short = [], Decimal(0)
    raised, dated = order["order_date"], inv.get("invoice_date")
    if dated and raised > dated:
        reasons.append([False, f"Raised on {day(raised)}, after the invoice"])
    if not inv.lines_complete():
        reasons.append([False, "The invoice has no items to compare"])
    else:
        for i in range(len(inv.lines)):
            if i not in pairs:
                reasons.append([False, f"{inv.line(i, 'description')} isn't on it"])
        for n in dict.fromkeys(pairs.values()):
            line, mine = lines[n], [i for i in pairs if pairs[i] == n]
            left, billed = line["quantity_ordered"] - line["quantity_billed"], sum(inv.line(i, "quantity") for i in mine)
            agreed = agreed_price(inv, line, order["tax_rate"])
            prices_ok = all(price_agrees(inv.line(i, "unit_price"), agreed, i in suggested) for i in mine)
            reasons.append([prices_ok, f"{line['description']} at {money(line['unit_price'])}" + ("" if prices_ok else ", a different price")])
            enough = billed <= left
            reasons.append([enough, f"{qty(left)} left, and this bills {qty(billed)}" if enough else f"Only {qty(left)} left, and this bills {qty(billed)}"])
            short += max(billed - left, Decimal(0))
    period = inv.period()
    if period and order["service_start"] and not order["service_start"] <= period[0] <= period[1] <= order["service_end"]:
        reasons.append([False, "The service dates are outside the order's"])
    value = sum(line["quantity_ordered"] * line["unit_price"] for line in order["lines"])
    return {"po": order["po_number"], "raised": day(raised), "owner": order["owner_name"], "value": str(value), "fits": bool(reasons) and all(ok for ok, _ in reasons),
            "reasons": reasons, "failed": sum(not ok for ok, _ in reasons), "short": str(short)}


NO_PO = "po:not_printed"


def infer_po(inv, vendor, orders, chosen=None, suggest=gemini.match_wording):
    """For an invoice with no PO number at all. orders are the vendor's open POs with their lines.

    Returns (Result, order or None). One fit is inferred. Otherwise a person chooses.
    """
    # Ask AI once, about every order together, and only if wording alone finds no order that fits
    cards = {o["po_number"]: fit(inv, o, None) for o in orders}
    if orders and inv.lines_complete() and not any(c["fits"] for c in cards.values()):
        texts = list(dict.fromkeys(line["description"] for o in orders for line in o["lines"]))
        unknown = {i + 1: inv.line(i, "description") for i in range(len(inv.lines)) if words(inv.line(i, "description")) not in map(words, texts)}
        if unknown:
            suggest(unknown, dict(enumerate(texts, 1)))
        cards = {o["po_number"]: fit(inv, o, suggest) for o in orders}
    ranked = sorted(cards.values(), key=lambda c: (not c["fits"], c["failed"], Decimal(c["short"]), c["po"]))
    fits = [c["po"] for c in ranked if c["fits"]]
    by_number = {o["po_number"]: o for o in orders}
    common = dict(rule="With no PO number, we compare the vendor's open orders. An order fits if it was raised in time and covers every item, price and quantity. If exactly one fits, we use it. If not, a person chooses.",
                  rows=[row(c["po"], "Fits" if c["fits"] else "Doesn't fit", ". ".join(text for ok, text in c["reasons"] if ok == c["fits"]), c["fits"], "Fits", "No") for c in ranked],
                  columns=("This invoice", "Why"))
    if len(fits) == 1 and not chosen:
        only = fits[0]
        others = f"{len(ranked) - 1} other open order{'s' if len(ranked) > 2 else ''} from {vendor['name']}" if len(ranked) > 1 else ""
        visual = {"type": "po_cards", "cards": ranked, "inferred": only}
        return Result(PASSED, f"We worked out it's for {only}", f"The invoice shows no PO number. {only} is the only open order that fits, so we inferred it.", visual=visual,
                      explained=[f"No PO number is printed. We inferred {only}, the only open order that fits: it covers every item, price and quantity." + (f" We ruled out {others}." if others else "")], **common), by_number[only]
    if fits:
        title, detail = "It could be for more than one order", f"The invoice shows no PO number, and {_listed(fits)} {'both' if len(fits) == 2 else 'all'} fit."
        question, step = "Which purchase order is this invoice for?", "Choose the right order. We'll then run the match again."
    elif ranked:
        why = next(text for ok, text in ranked[0]["reasons"] if not ok)
        title, detail = "We couldn't find an order that fits", f"The invoice shows no PO number. {ranked[0]['po']} is the closest, but it doesn't fit: {why[0].lower() + why[1:]}."
        question, step = "Which purchase order is this invoice for?", "Ask the vendor or the purchasing team. If you know the order, choose it and we'll run the match again."
    else:
        title, detail = "We couldn't find an order that fits", f"The invoice shows no PO number, and {vendor['name']} has no open orders."
        question, step = "Was this ordered, and is there a purchase order for it?", "Ask the purchasing team, or reject it."
    problem = Problem("po", title, detail, question, PURCHASING, step, NO_PO, action="choose_po" if ranked else "", visual={"type": "po_cards", "cards": ranked, "inferred": None})
    return held([problem], **common), by_number.get(chosen)


def check_po(inv, vendor, order):
    """order is the PO with the number on the invoice, or None."""
    number = inv.get("po_number")
    common = dict(rule="The PO must exist, be open and belong to this vendor.", marks=inv.marks("po_number"))
    hold = lambda title, detail, question, owner: Problem("po", title, detail, question, owner, "Ask which order is right, then reject this or ask for a corrected invoice.", f"po:{number}:{title}")
    if not number:
        return held([hold("The invoice doesn't show a PO number", "There's no clear PO number on the invoice.", "Which purchase order is this invoice for?", PURCHASING)],
                    rows=[row("PO number", "Blank", "", False, bad="Missing")], **common)
    if not order:
        return held([hold(f"{number} isn't in our records", f"We have no purchase order numbered {number}.", f"What is the right PO number for this invoice? It shows {number}.", PURCHASING)],
                    rows=[row("PO number", number, "No match", False)], **common)
    if not vendor:
        return Result(NOT_RUN, "PO not checked", f"{order['po_number']} exists, but we can't confirm it belongs to this vendor until the vendor is confirmed.")
    same_vendor, is_open = order["vendor_id"] == vendor["vendor_id"], order["status"] == "open"
    rows = [row("PO number", number, order["po_number"], True), row("Vendor", vendor["name"], order["vendor_name"], same_vendor),
            row("PO status", "", order["status"].capitalize(), is_open, "Open", "Not open")]
    if not same_vendor:
        return held([hold(f"{order['po_number']} belongs to another vendor", f"{order['po_number']} was raised for {order['vendor_name']}, not {vendor['name']}.",
                          f"Which purchase order should {vendor['name']} be billing?", order["owner_name"])], rows=rows, **common)
    if not is_open:
        return held([hold(f"{order['po_number']} is closed", f"{order['po_number']} is closed, so it can't take another invoice.",
                          f"Should this invoice go against a different PO, or should {order['po_number']} be reopened?", order["owner_name"])], rows=rows, **common)
    return Result(PASSED, f"{order['po_number']} is open", f"{order['po_number']} is open and was raised for {vendor['name']}.", rows=rows, **common)


def check_match(inv, order, net, suggest=gemini.match_wording, *, wording=None, history=()):
    """Compare each invoice line with the PO. Returns (Result, {"lines": [...], "charges": [...]} or None).

    history is what approved invoices have already billed on this PO: [{line_number, quantity, increase, run, number, date}].
    suggest asks AI about wording only.
    """
    if order and inv.lump_sum and net is not None:
        left = sum((l["quantity_ordered"] - l["quantity_billed"]) * l["unit_price"] for l in order["lines"])
        compare = "equals everything" if net == left else f"is {money(abs(net - left))} {'more' if net > left else 'less'} than what's"
        return Result(NOT_RUN, "Items not matched", f"There are no items to match. The amount before tax, {money(net)}, {compare} left on {order['po_number']}."), None
    if not order or net is None or not inv.lines_complete():
        what = "the purchase order" if not order else "the invoice amounts"
        return Result(NOT_RUN, "Items not matched", f"We couldn't confirm {what}, so this check didn't run."), None

    po, owner, rate = order["po_number"], order["owner_name"], order["tax_rate"]
    po_lines = {line["line_number"]: line for line in order["lines"]}
    pairs, suggested = pair_lines(inv, po_lines, wording.wrap(suggest) if wording else suggest)
    billed = {n: sum(inv.line(i, "quantity") for i in pairs if pairs[i] == n) for n in dict.fromkeys(pairs.values())}
    left = {n: line["quantity_ordered"] - line["quantity_billed"] for n, line in po_lines.items()}
    rows, explained, problems, charges = [], [], [], []
    increase = {n: Decimal(0) for n in billed}  # how much more than the PO price, before tax

    for i in range(len(inv.lines)):
        description, quantity, price = (inv.line(i, k) for k in ("description", "quantity", "unit_price"))
        shown = f"{description}: {qty(quantity)} at {money(price)}"
        if i not in pairs:
            rows.append(row(f"Line {i + 1}", shown, "No matching item", False, bad="Not on PO"))
            amount = cents(inv.line(i, "line_total") / (1 + rate)) if inv.includes_tax() else inv.line(i, "line_total")
            charges.append({"description": description, "amount": str(amount)})
            matched = [po_lines[n]["description"] for n in billed]
            problems.append(Problem(
                "charge", f"{money(amount)} isn't on {po}", f"\"{description}\" isn't on the order." + (f" The rest of the invoice matches: {_listed(matched)}." if matched else ""),
                f"Did you agree to \"{description}\" for {money(amount)}?", owner, "Ask the PO owner. If they agreed, accept it with a reason. If not, reject the invoice.",
                f"charge:{po}:{words(description)}:{amount}", action="accept",
                visual={"type": "charge", "matched": [[f"{qty(q)} × {po_lines[n]['description']}", str(sum(inv.line(k, "line_total") for k in pairs if pairs[k] == n))] for n, q in billed.items()],
                        "text": description, "amount": str(inv.line(i, "line_total"))}))
            continue
        n = pairs[i]
        line, by_ai = po_lines[n], i in suggested
        agreed = agreed_price(inv, line, rate)
        more = (price - agreed) / (1 + rate) * quantity if inv.includes_tax() else (price - agreed) * quantity
        price_ok, quantity_ok = price_agrees(price, agreed, by_ai), quantity > 0 and billed[n] <= left[n]
        record = f"{line['description']}: {qty(left[n])} left at {money(line['unit_price'])}" + (f" ({money(agreed)} with tax)" if inv.includes_tax() else "")
        result = row(f"Line {i + 1}", shown, record, price_ok and quantity_ok, bad="Price differs" if not price_ok else "Too many")
        change = abs(price - agreed) / agreed if agreed else Decimal(0)
        direction = "more" if price > agreed else "less"
        if price_ok:
            increase[n] += max(cents(more), Decimal(0))
            if price != agreed:
                explained.append(f"\"{description}\" costs {money(abs(price - agreed))} {direction} than the PO price of {money(agreed)}. That's {percent(change.quantize(Decimal('0.0001')))}, within the 2% we allow.")
        if by_ai and price_ok and quantity_ok:
            explained.append(f"\"{description}\" is our \"{line['description']}\". {suggested[i].rstrip('.')}. The price agrees.")
        if price_ok and quantity_ok and (by_ai or price != agreed):
            result.update(result="Explained", tone="note")
        rows.append(result)
        if not price_ok and by_ai:
            problems.append(Problem("match", f"We can't tell what \"{description}\" is", f"It may be our \"{line['description']}\", but the price is {money(price)}, not {money(agreed)}. With different wording, the price must be exact.",
                                    f"Is \"{description}\" the same as \"{line['description']}\", and did you agree to {money(price)}?", owner, "Ask the PO owner, then reject the invoice or ask for a corrected one.",
                                    f"match:{po}:{words(description)}:{price}", visual={"type": "compare", "left": [description, money(price)], "right": [line["description"], money(agreed)]}))
        elif not price_ok:
            increase[n] += max(cents(more), Decimal(0))
            problems.append(Problem("price", f"\"{description}\" costs {percent(change.quantize(Decimal('0.0001')))} {direction} than agreed", f"The invoice charges {money(price)}, and the PO price is {money(agreed)}. We allow up to 2%.",
                                    f"Did you agree to {money(price)} for \"{line['description']}\"?", owner, "Ask the PO owner. If they agreed, accept it with a reason. If not, reject the invoice.",
                                    f"price:{po}:{n}:{price}:{quantity}", action="accept", visual={"type": "compare", "left": ["Invoice price", money(price)], "right": ["PO price", money(agreed)]}))

    for n, quantity in billed.items():
        if quantity > left[n] or quantity <= 0:
            line, excess = po_lines[n], quantity - left[n]
            already = [{"number": h["number"], "date": h["date"], "quantity": str(h["quantity"]), "run": h["run"]} for h in history if h["line_number"] == n]
            before = line["quantity_billed"] - sum((h["quantity"] for h in history if h["line_number"] == n), Decimal(0))
            if before:
                already.insert(0, {"number": "Billed before this system", "date": "", "quantity": str(before), "run": None})
            cost = excess * line["unit_price"]
            problems.append(Problem(
                "quantity", f"It bills {qty(excess)} more than we ordered" if quantity > 0 else "The quantity isn't a normal amount",
                f"\"{line['description']}\": {qty(line['quantity_ordered'])} ordered, {qty(line['quantity_billed'])} already billed, so {qty(left[n])} {'is' if left[n] == 1 else 'are'} left. This invoice bills {qty(quantity)}. The excess is {qty(excess)}, worth {money(cost)} before tax.",
                f"Did you order {qty(excess)} more of \"{line['description']}\"?", owner, "Ask the PO owner. This can't be approved as it stands, so reject it or ask for a corrected invoice.",
                f"quantity:{po}:{n}:{quantity}:{left[n]}",
                visual={"type": "excess", "item": line["description"], "ordered": str(line["quantity_ordered"]), "billed": str(line["quantity_billed"]), "this": str(quantity), "left": str(left[n]),
                        "excess": str(excess), "cost": str(cost), "history": already}))

    # Every approved price increase on this PO, plus this one, against one limit
    spent = sum((h["increase"] for h in history), Decimal(0))
    value = sum(line["quantity_ordered"] * line["unit_price"] for line in order["lines"])
    limit = min(cents(value * PRICE_ALLOWANCE), Decimal(100))
    rise = sum(increase.values(), Decimal(0))
    if rise and spent + rise > limit and not any(p.code == "price" for p in problems):
        problems.append(Problem("price", f"Price increases on {po} are over the limit", f"This invoice adds {money(rise)} to {money(spent)} already approved, which makes {money(spent + rise)}. The limit for this order is {money(limit)}.",
                                f"Do you accept {money(rise)} more on {po}?", owner, "Ask the PO owner. If they agree, accept it with a reason. If not, reject the invoice.", f"price_total:{po}:{rise}:{spent}", action="accept",
                                visual={"type": "compare", "left": ["Increases with this one", money(spent + rise)], "right": ["Limit for this order", money(limit)]}))

    expected_net = sum((billed[n] * po_lines[n]["unit_price"] for n in billed), Decimal(0))
    from_lines = cents(inv.lines_total() / (1 + rate)) if inv.includes_tax() else inv.lines_total()
    line = row("Amount before tax", money(net), money(expected_net), net == expected_net)
    if net != expected_net and net == from_lines:
        line.update(result="See above", tone="note")
    rows.append(line)
    general = []
    expected_tax, tax_ok = tax_check(inv, net, rate) if inv.get("tax_amount") is not None else (cents(net * rate), True)
    if inv.get("tax_amount") is not None:
        rows.append(row("Tax, at the PO's rate", money(inv.get("tax_amount")), f"{money(expected_tax)} at {percent(rate)}", tax_ok, good="Match" if expected_tax == inv.get("tax_amount") else "Rounding"))
    if not tax_ok:
        general.append((f"the tax is {money(inv.get('tax_amount'))}, and the PO's {percent(rate)} rate gives {money(expected_tax)}", ["Tax on the invoice", money(inv.get("tax_amount"))], ["Tax at the PO's rate", money(expected_tax)]))
    if net != from_lines:
        general.append((f"the amount before tax is {money(net)}, and the lines come to {money(from_lines)}", ["Amount before tax", money(net)], ["From the lines", money(from_lines)]))
    if inv.get("currency") != order["currency"]:
        rows.append(row("Currency", inv.get("currency") or "Blank", order["currency"], False))
        general.append((f"the currency is {inv.get('currency') or 'unclear'}, and the PO is in {order['currency']}", ["Currency on the invoice", inv.get("currency") or "Unclear"], ["Currency on the PO", order["currency"]]))
    period = inv.period()
    if period and order["service_start"]:
        inside = order["service_start"] <= period[0] <= period[1] <= order["service_end"]
        rows.append(row("Service period", f"{day(period[0])} to {day(period[1])}", f"{day(order['service_start'])} to {day(order['service_end'])}", inside, "Inside", "Outside"))
        if not inside:
            general.append(("the service period is outside the dates on the PO", ["Service period", f"{day(period[0])} to {day(period[1])}"], ["Dates on the PO", f"{day(order['service_start'])} to {day(order['service_end'])}"]))
    for text, mine, ours in general:
        text = text[0].upper() + text[1:]
        problems.append(Problem("match", f"It doesn't match {po}", f"{text}.", f"{text}. Did you agree to this?", owner, "Ask the PO owner, then reject the invoice or ask for a corrected one.", f"match:{po}:{text}",
                                visual={"type": "compare", "left": mine, "right": ours}))

    bill = {"lines": [{"line_number": n, "quantity": str(q), **({"increase": str(increase[n])} if increase[n] else {})} for n, q in billed.items()], "charges": charges}
    common = dict(rows=rows, marks=inv.line_marks("description", "quantity", "unit_price") + inv.marks("service_start", "service_end"),
                  rule="Each item must be on the PO, within the quantity left, at the PO price or up to 2% away. All increases on a PO together must stay within 2% of its value or $100, whichever is lower. Tax must use the PO's rate. If AI suggested that two descriptions mean the same item, the price must be exact.")
    if problems:
        return held(problems, explained=explained, **common), bill

    left_after = {n: left[n] - billed.get(n, 0) for n in po_lines}
    value_after = sum(left_after[n] * po_lines[n]["unit_price"] for n in po_lines)
    if value_after:
        remaining = _listed([f"{qty(q)} × {po_lines[n]['description']}" for n, q in left_after.items() if q])
        explained.append(f"This bills part of {po}. After it, {remaining} will be left, worth {money(value_after)} before tax.")
    count = len(inv.lines)
    prices = "at the agreed price" if not rise and all(inv.line(i, "unit_price") == agreed_price(inv, po_lines[pairs[i]], rate) for i in pairs) else "close to the agreed price"
    finding = f"{'The item is' if count == 1 else 'Both items are' if count == 2 else f'All {count} items are'} on {po}, {prices}{'' if count == 1 else 's'} and within what's left."
    return Result(PASSED, f"It matches {po}", finding, explained=explained, **common), bill


def recommend(results):
    """results is {step key: Result as dict}. Approval needs every check to pass, or a reviewer to resolve every problem."""
    checks = [results.get(key) for key, _ in STEPS if key != "recommend"]
    rule = "We recommend approval only when every check passes. A person always makes the final decision."
    problems = all_problems(results)
    unresolved = [p for p in problems if not p["resolution"]]
    if all(c and c["status"] in (PASSED, ACCEPTED) for c in checks) and not unresolved:
        if not problems:
            return Result(PASSED, "Ready to approve", f"All {len(checks)} checks passed.", rule=rule)
        count = f"{len(problems)} exception{'s' if len(problems) > 1 else ''}"
        return Result(ACCEPTED, "Ready to approve, with exceptions", f"{count} accepted by a reviewer. Every other check passed.", rule=rule)
    left = len(unresolved)
    return Result(REVIEW, unresolved[0]["title"], f"{left} problem{'s need' if left != 1 else ' needs'} resolving before this can be approved.", rule=rule)
