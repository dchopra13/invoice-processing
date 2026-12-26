# Invoice processing: PDF to decision

Case study build (PS-1). An AP team member uploads a vendor invoice PDF, watches each check run, and gets
a recommendation with reasons. It must process real files. No simulated steps, canned results or fake delays.

Assumptions, proposals and open questions live in `README.md`. Keep it current when a decision changes.

## Current scope
Happy path only. **Do not build edge cases** until the happy path works end to end and the user has agreed
their design. Build the exact-match invoice first, then the BrightDesk invoice.

Flow: upload > extract > check vendor > check totals and tax > check for a repeated invoice number >
find the PO > match against what's left on it > recommend > a person approves > update the PO balance
and confirm it saved.

### Happy path: BrightDesk Supplies, part-billing PO-1007
- PO: 10 office chairs at $150 and 5 desks at $400 = $3,500 before tax
- Invoice: 6 chairs and 5 desks = $2,900 + 8% tax ($232) = $3,132
- Vendor name and item descriptions are worded slightly differently from our records
- Expected: recommended for approval, with every difference explained
- After approval: 4 chairs ($600 before tax) left on PO-1007

## Design decisions
- AI reads the invoice and helps match wording. Code does the maths and makes the recommendation.
- Missing or unclear information is flagged, never guessed.
- Only a person can approve or reject. The app does not make payments.
- For now, any failed check means "Needs review", with the reason, an owner and a specific question.
- If something breaks, show an error. Never recommend approval by default.
- Fictional data only. POs and vendors load from CSV files.
- Running costs stay at zero.
- API keys never go in chat, code, commits or logs. Use environment variables or a secrets store.

## Ways of working
- Work in stages. For each: explain the approach and trade-offs, build, test, and tell the user how to
  verify it. **Wait for approval before starting the next stage.**
- Explain decisions in plain business language, as to a non-technical buyer.
- Commit working code after each stage.
- Challenge the user's decisions when there is a better approach.
- Do not treat a "Proposed" item in `README.md` as decided until the user confirms it.
