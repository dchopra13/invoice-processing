# Invoice processing: from PDF to decision

A web app for an accounts payable (AP) team. Upload a vendor invoice PDF, watch each check run, and get a
clear recommendation with reasons. A person makes the final decision.

**Status:** planning. No app code yet.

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

## Assumptions

- All vendors, POs and invoices are fictional.
- One currency (USD) and one PO per invoice.
- PO amounts are before tax, so invoices are matched to POs before tax.
- There is no goods-received data in the brief. The app checks what was ordered, not what was delivered.
  A real rollout should add a delivery check.

## Proposed, awaiting confirmation

- **Stack:** Python (FastAPI), Gemini API free tier, Neon Postgres, Render.
- **CSV role:** CSVs supply the starting data; the database holds live balances after that.
- **Exact-match test:** uses its own vendor and PO, so it does not use up PO-1007.
- **Vendor names:** a differently worded name passes only if the tax ID matches our records.
- **Item wording:** an AI suggestion counts only if code confirms the price and remaining quantity.
- **Tax:** the expected rate is stored on the PO.
- **Tolerance:** a one-cent rounding allowance on totals; no price or quantity tolerance.
- **"Needs review" invoices:** cannot be approved until override rules are designed.
- **Access:** a shared access code, with the approver's name recorded.
- **Demo reset:** one control restores the starting data so the demo can be repeated.
