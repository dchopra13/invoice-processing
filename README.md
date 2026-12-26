# Invoice processing: from PDF to decision

A web app for an accounts payable (AP) team. Upload a vendor invoice PDF, watch each check run, and get a
clear recommendation with reasons. A person makes the final decision.

**Status:** Stage 1 (foundations) is live. Stages 2 to 4 will be built together in a redesigned interface;
the design is awaiting sign-off (see `docs/mockups/`). The app shows live PO balances, with an
access link and a demo reset. It does not read invoices yet.

To put it online, follow [docs/SETUP.md](docs/SETUP.md).

## Process

| # | Step | Done by | Question it answers | If not |
|---|---|---|---|---|
| 1 | Upload | Person | Is this a readable PDF? | Error |
| 2 | Extract | AI, then code | Are all the required details there? | Needs review |
| 3 | Vendor | Code | Is this an approved vendor? | Needs review |
| 4 | Totals and tax | Code | Do the lines, tax and total add up? | Needs review |
| 5 | Repeat check | Code | Is this invoice number new for this vendor? | Needs review |
| 6 | Find PO | Code | Is there an open PO for this vendor? | Needs review |
| 7 | Match to PO | AI suggests, code verifies | Do the items and prices agree, within what's left? | Needs review |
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
- One currency (USD) and one PO per invoice.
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
- **Sleep on free hosting:** the app sleeps when idle, so the first visit can take about a minute.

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

1. **Foundations:** starting data, two test PDFs, answer key, database, access code, reset, live on Render
2. **Read, check and decide** (Stages 2 to 4, built together): the Harbor Paper invoice from upload to
   approval, inside the full interface
5. **Happy-path variety:** BrightDesk, then the three further invoices
6. **Polish**
7. **Edge cases, then demo**

## Proposed, awaiting confirmation

- **Tolerance:** a one-cent rounding allowance on totals; no price or quantity tolerance.
- **Model:** `gemini-3.5-flash-lite`. It read 8 of 9 test images perfectly in 4 to 6 seconds, including scans.
  Two larger models timed out and a third was overloaded.
- **Checking scans:** one AI reading, then checks against our own records and the invoice's maths. On the worst
  test scan, two models misread the tax ID identically, so a second reading would have agreed with the
  mistake. The vendor file catches it. This was a small test. Remaining risk: a misread invoice number has
  nothing to be checked against, so the reviewer sees where it was read on the page.
- **Tax rate:** the totals step uses the rate printed on the invoice; the match step compares it with the PO.
- **Reason for a decision:** required to reject, optional to approve.
- **Reset demo:** also clears invoice history and saved PDFs.

## Project layout

| Folder | Contents |
|---|---|
| `data/` | Starting vendors, POs and PO lines (CSV) |
| `samples/invoices/` | Test invoice PDFs, created by `tools/make_invoices.py` |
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
