# Invoice processing: from PDF to decision

A web app for an accounts payable (AP) team. Upload a vendor invoice PDF, watch each check run, and get a
clear recommendation with reasons. A person makes the final decision.

**Status:** the happy path and four levels of edge cases work end to end, using real Gemini readings and real
checks. There are 24 sample invoices.

To put it online, follow [docs/SETUP.md](docs/SETUP.md).

## Process

| # | Step | Done by | Question it answers | If not |
|---|---|---|---|---|
| 1 | Upload | Person | Is this a readable PDF? | Error |
| 2 | Read | AI, then code | Is it an invoice, with every detail we need? | Needs review |
| 3 | Company | Code | Is it billed to us? | Needs review |
| 4 | Vendor | Code | Is this an approved vendor? | Needs review |
| 5 | Bank details | Code | Are they the ones we hold? | Needs review |
| 6 | Totals and tax | Code | Do the lines, tax and total add up? | Needs review |
| 7 | Find PO | Code | Which open order is it for? | Needs review |
| 8 | Match to PO | AI suggests wording, code verifies | Are the items, prices and quantities within what we agreed? | Needs review |
| 9 | Repeat check | Code | Have we been billed for this already? | Needs review |
| 10 | Recommend | Code | Did every check pass, or has a person resolved every problem? | Needs review |
| 11 | Decide | Person | Approve or reject? | PO unchanged |
| 12 | Update PO | Code | Is everything still true, and did the new balance save? | Refused, or error |

A technical failure at any step shows an error, never a recommendation to approve.

## Edge cases: four levels

Each level is harder to catch than the last, because the app has to look further than the page.

| Level | Where we look | Response | Held | Passes |
|---|---|---|---|---|
| 1. The invoice has a problem of its own | The invoice alone | Send it back | Wrong total, lump sum, another company, missing details, not an invoice | A cent of tax rounding; our name written differently |
| 2. It doesn't say which order it's for | Our open orders | Work it out | Several orders fit, or none | Only one order fits, so it's inferred |
| 3. It bills more than we agreed | The order and everything billed so far | Isolate the excess, ask the PO owner | Too many items, a fee nobody agreed, a price over 2% | Exactly what's left; a price within 2% |
| 4. Everything matches, but it shouldn't be paid | Past invoices and vendor records | Stop and investigate | A repeated or near-identical invoice, changed bank details | A new month's bill for the same amount; the usual account in another format |

### What a reviewer can do about a hold

| Problem | Options |
|---|---|
| Not an invoice, wrong company, wrong totals, lump sum, missing details, too many items | Reject it. A message to copy is ready. |
| No PO number | Choose the order; the match runs again |
| Extra charge, or price over the limit | Accept it with a reason, or reject |
| Near-identical invoice | Mark it as genuine with a reason, or reject |
| Copy of an approved invoice | Reject only |
| Different bank details | Call the number in the vendor file and record who, when and the outcome. Only "confirmed" allows approval; "not theirs" can't be overridden |

Every problem is shown, most serious first, and is resolved on its own. A resolution counts only while the
problem and its amounts stay the same.

### The rules in detail

- **Company:** only the name is compared. Capitals, punctuation, "&" or "and", and "Inc." or "Incorporated" don't
  matter, and a department or address beside the name is ignored. Any other extra word is a different company.
- **Rounding:** the tax may be one cent out, or match the total of tax worked out line by line. Subtotal plus tax
  must equal the printed total exactly.
- **Inferring a PO:** only when no PO number is printed. An unreadable, unknown or closed number, or another
  vendor's, is held.
- **Price:** each item within 2% of its PO price, and all approved increases on a PO within 2% of its value or $100,
  whichever is lower. If AI matched the wording, the price must be exact. Accepted fees don't use this allowance.
- **Repeats:** hold the same number (ignoring punctuation and lookalikes such as 0 and O), the same PO item for
  overlapping dates, or, without service dates, the same items and total with the same date or a number that only
  gained a suffix. Rejected invoices don't count, so a corrected copy can be sent again.
- **Not an invoice:** needs both the AI's opinion and the document's printed title, so one mistake can't block a
  good invoice.
- **Text aimed at the AI** is treated as content. Tested with a real reading of an invoice that tells it to approve.

## Key decisions

| Decision | Why |
|---|---|
| AI reads and suggests wording matches; code does the maths and recommends | The same facts always give the same answer, and each reason can be traced |
| Missing or unclear information is flagged | A wrong guess costs more than a question |
| Only a person approves or rejects; the app makes no payments | Accountability stays with the AP team |
| Any failed check means "Needs review", with evidence, rule, owner, question and next step | The reviewer knows what to do next |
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
| Held invoices can be approved only through the resolution agreed for that problem | A general override would undo every other rule |
| If the main model is overloaded, silent or over its limit, one backup model is tried, and the screen says which model read the invoice | On test days, overload was the most common failure |
| Messages to vendors and PO owners are drafts to copy | The app never contacts anyone |
| Changed starting data resets the demo automatically, once, when a new version starts | New starting balances can't be merged into ones that invoices have already changed |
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
- A vendor whose name matches exactly passes even if the invoice shows no tax ID. A tax ID that differs from our
  record never passes.
- PO amounts are before tax, so invoices are matched to POs before tax.
- The brief has no goods-received data. We store quantity received on each PO line, but no check uses it
  yet, so the app confirms what was ordered, not what was delivered.
- Vendors' alternative names are stored but no check uses them. An unknown name needs a matching tax ID.
- If an invoice shows no bank details, it passes with a note: payment should use the account on file.
- A line with only an amount, beside itemised lines, is treated as a single charge.
- The access code keeps out casual visitors. It is not a login: anyone with the link can use the app, and
  everyone shares the same demo data.
- PO-1005 is a monthly service: 4 cleaning visits a month, November 2026 to January 2027. November's visits
  are recorded as received; nothing has been billed yet.
- The database, not the CSVs, holds live balances. Editing a CSV has no effect until the demo is reset.

## Known limitations

- **Shared demo data:** everyone with the link sees and changes the same data. If two people use the demo at
  once, one person's approval or reset affects the other. Separate workspaces would fix this.
- **POs and vendors can't be edited in the app:** if a PO owner agrees to more items, the order has to be changed in
  the starting data.
- **Names aren't verified:** without logins, the app can't prove who approved or who made a call.
- **A repeated bill with a new number and a new date passes** with a note if it shows no service dates. The PO balance
  is the backstop.
- **Corrected copies aren't linked** to the invoice they replace.
- **Monthly quantity isn't enforced:** for PO-1005 the app checks the service dates and quantity left, not
  "4 visits a month".
- **Small accuracy sample:** the AI reading has been tested on 24 samples and a few degraded scans.
- **Sleep on free hosting:** the app sleeps when idle, so the first visit can take about a minute. A sleeping
  server can also lose a button press, so after 10 quiet minutes the page wakes it before sending anything.

## AI use

| Situation | Gemini requests |
|---|---|
| Item wording matches the PO | 1 |
| Items worded differently, or a charge that isn't on the PO | 2 |
| Resolving a problem or checking again | 0, unless the first reading was incomplete |
| The main model fails | 1 more for each request, to the backup model |

Main model: Gemini 3.5 Flash-Lite. Backup: Gemini 3.1 Flash-Lite.

## Project layout

| Folder | Contents |
|---|---|
| `data/` | Starting vendors, POs and PO lines (CSV) |
| `samples/` | Sample PDFs, created by the scripts in `tools/`, and the sample lists |
| `app/` | The web app |
| `tests/` | Automated tests, expected results, the recorded happy-path baseline, and saved Gemini readings used only by tests |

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

To protect the happy path after any change (about 18 requests; compares with the recorded baseline):

```bash
python -m tests.happy_path compare
```
