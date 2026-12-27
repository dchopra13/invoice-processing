"""Reads the starting vendors and POs from CSV. Any problem rejects the whole load, naming the file and row."""
import csv
import hashlib
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path

DATA_DIR = Path(__file__).resolve().parent.parent / "data"

VENDOR_COLUMNS = ["vendor_id", "name", "alternative_names", "tax_id", "approval_status", "email", "phone",
                  "bank_name", "bank_routing_number", "bank_account_number"]
PO_COLUMNS = ["po_number", "vendor_id", "status", "order_date", "currency", "tax_rate", "owner_name",
              "owner_email", "service_start", "service_end"]
LINE_COLUMNS = ["po_number", "line_number", "description", "unit", "quantity_ordered", "quantity_received",
                "quantity_billed", "unit_price", "quantity_per_month"]


def our_company():
    """Who invoices should be billed to."""
    with (DATA_DIR / "company.csv").open(encoding="utf-8-sig", newline="") as f:
        return next(csv.DictReader(f))


def data_version():
    """Changes whenever a starting data file changes."""
    names = ("vendors.csv", "purchase_orders.csv", "po_lines.csv")
    return hashlib.sha256(b"".join((DATA_DIR / name).read_bytes() for name in names)).hexdigest()[:16]


class StartingDataError(Exception):
    def __init__(self, problems):
        self.problems = problems
        super().__init__("; ".join(problems))


class _Reader:
    """Converts one CSV file's values and collects every problem found."""

    def __init__(self, folder, filename, columns, optional, problems):
        self.filename, self.problems, self.rows = filename, problems, []
        try:
            with (Path(folder) / filename).open(encoding="utf-8-sig", newline="") as f:
                reader = csv.DictReader(f, strict=True)
                if reader.fieldnames != columns:
                    problems.append(f"{filename}: columns must be exactly {', '.join(columns)}")
                    return
                for row in reader:
                    row_number = reader.line_num
                    if None in row or None in row.values():
                        self.problem(row_number, "has the wrong number of values")
                        continue
                    row = {k: v.strip() for k, v in row.items()}
                    for column in columns:
                        if not row[column] and column not in optional:
                            self.problem(row_number, f"{column} is missing")
                    self.rows.append((row_number, row))
        except (OSError, UnicodeDecodeError, csv.Error) as e:
            problems.append(f"{filename}: could not be read ({type(e).__name__})")
            return
        if not self.rows and not problems:
            problems.append(f"{filename}: has no rows")

    def problem(self, row_number, message):
        self.problems.append(f"{self.filename} row {row_number}: {message}")

    def number(self, row_number, row, column):
        if not row[column]:
            row[column] = None
            return
        try:
            value = Decimal(row[column])
        except InvalidOperation:
            value = None
        if value is None or not value.is_finite() or value < 0:
            self.problem(row_number, f"{column} must be a number of zero or more")
            value = None
        row[column] = value

    def day(self, row_number, row, column):
        if not row[column]:
            row[column] = None
            return
        try:
            row[column] = date.fromisoformat(row[column])
        except ValueError:
            self.problem(row_number, f"{column} must be a date like 2026-11-30")
            row[column] = None

    def one_of(self, row_number, row, column, allowed):
        if row[column] and row[column] not in allowed:
            self.problem(row_number, f"{column} must be one of: {', '.join(allowed)}")

    def unique(self, *columns):
        seen = set()
        for row_number, row in self.rows:
            key = tuple(row[c] for c in columns)
            if key in seen:
                self.problem(row_number, f"{' + '.join(columns)} {' '.join(map(str, key))} appears more than once")
            seen.add(key)


def read_starting_data(folder=DATA_DIR):
    problems = []
    vendors = _Reader(folder, "vendors.csv", VENDOR_COLUMNS, {"alternative_names"}, problems)
    orders = _Reader(folder, "purchase_orders.csv", PO_COLUMNS, {"service_start", "service_end"}, problems)
    lines = _Reader(folder, "po_lines.csv", LINE_COLUMNS, {"quantity_per_month"}, problems)

    for n, row in vendors.rows:
        vendors.one_of(n, row, "approval_status", ["approved", "pending_approval", "not_approved"])
        # Several alternative names can be listed, separated by |
        row["alternative_names"] = [x.strip() for x in row["alternative_names"].split("|") if x.strip()]
    vendors.unique("vendor_id")
    vendors.unique("tax_id")

    vendor_ids = {row["vendor_id"] for _, row in vendors.rows}
    for n, row in orders.rows:
        orders.one_of(n, row, "status", ["open", "closed"])
        orders.one_of(n, row, "currency", ["USD"])
        orders.number(n, row, "tax_rate")
        if row["tax_rate"] is not None and row["tax_rate"] >= 1:
            orders.problem(n, "tax_rate must be a fraction, such as 0.08 for 8%")
        for column in ("order_date", "service_start", "service_end"):
            orders.day(n, row, column)
        if (row["service_start"] is None) != (row["service_end"] is None):
            orders.problem(n, "service_start and service_end must be given together")
        elif row["service_start"] and row["service_start"] > row["service_end"]:
            orders.problem(n, "service_start is after service_end")
        if row["vendor_id"] not in vendor_ids:
            orders.problem(n, f"vendor {row['vendor_id']} is not in vendors.csv")
    orders.unique("po_number")

    po_numbers = {row["po_number"] for _, row in orders.rows}
    for n, row in lines.rows:
        for column in ("line_number", "quantity_ordered", "quantity_received", "quantity_billed", "unit_price",
                       "quantity_per_month"):
            lines.number(n, row, column)
        line_number = row["line_number"]
        if line_number is not None:
            if line_number < 1 or line_number != line_number.to_integral_value():
                lines.problem(n, "line_number must be a whole number from 1")
            else:
                row["line_number"] = int(line_number)
        if row["quantity_ordered"] == 0:
            lines.problem(n, "quantity_ordered must be more than zero")
        if None not in (row["quantity_ordered"], row["quantity_billed"]) and row["quantity_billed"] > row["quantity_ordered"]:
            lines.problem(n, "quantity_billed is more than quantity_ordered")
        if row["unit_price"] is not None and row["unit_price"] != round(row["unit_price"], 2):
            lines.problem(n, "unit_price must have at most two decimal places")
        if row["po_number"] not in po_numbers:
            lines.problem(n, f"PO {row['po_number']} is not in purchase_orders.csv")
    lines.unique("po_number", "line_number")

    with_lines = {row["po_number"] for _, row in lines.rows}
    for n, row in orders.rows:
        if row["po_number"] not in with_lines:
            orders.problem(n, f"PO {row['po_number']} has no lines in po_lines.csv")

    if problems:
        raise StartingDataError(problems)
    return {"vendors": [r for _, r in vendors.rows], "purchase_orders": [r for _, r in orders.rows],
            "po_lines": [r for _, r in lines.rows]}
