# Invoice processing: from PDF to decision

A web app for an accounts payable (AP) team. Upload a vendor invoice PDF, watch each check run, and get a
clear recommendation with reasons. A person makes the final decision.

**Status:** the happy path works end to end. Five sample invoices go from upload to an updated PO balance, using
real Gemini readings and real checks. Edge cases are next and have not been built.

To put it online, follow [docs/SETUP.md](docs/SETUP.md).

## Process

| # | Step | Done by | Question it answers | If not |
|---|---|---|---|---|
| 1 | Upload | Person | Is this a readable PDF? | Error |
| 2 | Extract | AI, then code | Are all the required details there? | Needs review |
| 3 | Vendor | Code | Is this an approved vendor? | Needs review |
| 4 | Totals and tax | Code | Do the lines, tax and total add up, at the invoice's own tax rate? | Needs review |
| 5 | Repeat check | Code | Is this invoice number new for this vendor? | Needs review |
| 6 | Find PO | Code | Is there an open PO for this vendor? | Needs review |
| 7 | Match to PO | AI suggests, code verifies | Do the items, prices and tax rate agree with the PO, within what's left? | Needs review |
| 8 | Recommend | Code | Did every check pass? | Needs review |
| 9 | Decide | Person | Approve or reject? | PO unchanged |
| 10 | Update PO | Code | Did the new balance save? | Error |

A technical failure at any step shows an error, never a recommendation to approve.

## Key decisions

| Decision | Why |
|---|---|
| AI reads and suggests wording matches; code does the maths and recommends | The same facts always give the same answer, and each reason can be traced |
| Missing or unclear information is flagged | A wrong guess costs more than a question |
| Only a person approves or rejects; the app makes no payments | Accountability stays with the AP team |
| Any failed check means "Needs review", with reason, owner and question | The reviewer knows what to do next |
| Errors never lead to approval | A broken check is not a passed check |
| POs and vendors load from CSV | The brief describes POs kept in a spreadsheet |
| One AI reading per invoice, using `gemini-3.5-flash-lite` | On the worst test scan, two models misread the tax ID identically, so a second reading would have agreed with the mistake. Our vendor file catches it |
| For scans, the reviewer confirms the invoice number against a close-up | Nothing in our records can catch a misread invoice number |
| The PDF's own text must contain each key value the AI reads | A value the AI invented would not be there |
| Code converts printed amounts and dates, and checks them against the AI's version | In testing, the AI once copied an amount correctly but converted it wrongly |
| AI sees item descriptions but not prices when matching wording | Price stays an independent check on its suggestion |
| Everything is checked again at the moment of approval | Another invoice may have used up the PO in the meantime |
| The new balance is read back after saving | "Saved" is shown only when it is confirmed |
| A reason is required to reject, optional to approve | Compulsory reasons on approvals become "ok" |
| Reset also clears invoices and saved PDFs | Otherwise the repeat check would flag the same sample next time |
| Zero running cost | Suits a case study using fictional data |
| CSVs supply the starting data; the database holds live balances | Balances must survive restarts, and an approval must not rewrite the source files |
| A "Reset demo" button restores the starting data | Without it, running the same invoice twice is correctly flagged as a repeat |
| A differently worded vendor name passes only if the tax ID matches | Lookalike names are a common fraud tactic, so wording alone is not proof |
| An AI wording match on an item counts only if code confirms price and remaining quantity | AI suggests; the numbers decide |
| The expected tax rate is stored on the PO | The rate is checked against our record, not just the invoice's own maths |
| "Needs review" invoices cannot be approved yet | Overrides need their own rules, to be designed with the edge cases |
| The AI sees page images only, never the file name or hidden PDF details | The reading comes from what is printed, and scans work the same way |
| PDFs and results are saved in the database | Free hosting loses local files on restart |
| Access code included in the shared link | Reviewers open the app in one click; strangers cannot use up the free AI limit |
| The live view shows each check as it actually finishes, with its real time | No simulated progress or added delays |
| Each check's result and evidence stay visible after the run | The decision can be explained later, not just watched live |
| Every invoice prints bank details; they are extracted and stored but not checked yet | Ready for a later check against the vendor file |
| Extraction checks must also work on scans | Scans have no text to search, so searching the PDF text cannot be the only safeguard |
| Expected results are recorded separately from the app | Tests compare the app with an answer key it never sees |
| Python (FastAPI), Gemini API free tier, Neon Postgres, Render | One small app; free; the database does not expire after 30 days as Render's free one does |

## Assumptions

- All vendors, POs and invoices are fictional.
- One currency (USD) and one PO per invoice. A "$" sign is read as USD.
- A date like 12/01/2026 is read as month/day/year, and the evidence says so.
- Amounts must agree to the cent after rounding. There is no tolerance yet; that belongs with the edge cases.
- An invoice number counts as repeated if the same vendor's invoice is approved or was uploaded earlier and is
  still waiting. Rejected invoices don't count, so a corrected copy can be sent again.
- A vendor whose name matches exactly passes even if the invoice shows no tax ID. A tax ID that differs from our
  record never passes.
- PO amounts are before tax, so invoices are matched to POs before tax.
- The brief has no goods-received data. We store quantity received on each PO line, but no check uses it
  yet, so the app confirms what was ordered, not what was delivered.
- Vendors' alternative names, bank details and phone number are also stored, but no check uses them yet.
- The access code keeps out casual visitors. It is not a login: anyone with the link can use the app, and
  everyone shares the same demo data.
- PO-1005 is a monthly service: 4 cleaning visits a month, November 2026 to January 2027. November's visits
  are recorded as received; nothing has been billed yet.
- The database, not the CSVs, holds live balances. Editing a CSV has no effect until the demo is reset.

## Known limitations

- **Shared demo data:** everyone with the link sees and changes the same data. If two people use the demo at
  once, one person's approval or reset affects the other. Separate workspaces would fix this.
- **PO numbers must be printed:** without one, the app asks which PO applies. It does not search for likely ones.
- **Monthly quantity isn't enforced:** for PO-1005 the app checks the service dates and quantity left, not
  "4 visits a month".
- **Small accuracy sample:** the AI reading has been tested on five clean samples and a few degraded scans.
- **Sleep on free hosting:** the app sleeps when idle, so the first visit can take about a minute. A sleeping
  server can also lose a button press, so after 10 quiet minutes the page wakes it before sending anything.

## Test invoices

All five are happy-path invoices and should be recommended for approval.

| Invoice | What it proves | Ready by |
|---|---|---|
| Exact match | The whole process works | Stage 4 |
| BrightDesk part-bill of PO-1007 | Wording differences and part-billing are explained | Stage 5 |
| Tax-inclusive prices | Tax can be separated before matching | Stage 5 |
| Clear scan: PO-1005, November only (4 visits, $518.40 with tax) | Extraction checks work without searchable text, and a service period is read | Stage 5 |
| Multi-page | Lines are read across pages | Stage 5 |

## Build stages

1. **Foundations:** done
2. **Read, check and decide** (Stages 2 to 4 together): done
3. **Happy-path variety** (Stage 5): done
4. **Edge cases, then demo:** next, once their design is agreed

## Project layout

| Folder | Contents |
|---|---|
| `data/` | Starting vendors, POs and PO lines (CSV) |
| `samples/` | Test invoice PDFs, created by `tools/make_invoices.py`, and the sample list |
| `app/` | The web app |
| `tests/` | Automated tests, and the answer key in `tests/answer_key/` |

## Running it locally

Needs Python 3.13 and a Postgres database. Copy `.env.example` to `.env` and fill it in, then:

```bash
pip install -r requirements-dev.txt
```

```bash
uvicorn app.main:app --env-file .env
```

Tests wipe the database they use, so they refuse to run against anything but this machine:

```bash
TEST_DATABASE_URL=postgresql://postgres@localhost:5432/invoice_test python -m pytest
```

To compare real Gemini readings with the answer key (uses the free daily allowance):

```bash
python -m tests.live_check
```
