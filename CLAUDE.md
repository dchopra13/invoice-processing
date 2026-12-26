# Invoice processing: PDF to decision

Case study build (PS-1). An AP team member uploads a vendor invoice PDF, watches each check run, and gets
a recommendation with reasons. It must process real files. No simulated steps, canned results or fake delays.

Assumptions, proposals and open questions live in `README.md`. Keep it current when a decision changes.

## Current scope
Happy path only. **Do not build edge cases** until the happy path works end to end and the user has agreed
their design. Build the exact-match invoice first, then the BrightDesk invoice. By the end of Stage 5, add
three more happy-path invoices: tax-inclusive prices, a clear scan, and a multi-page invoice.

Flow: upload > extract > check vendor > check totals and tax > check for a repeated invoice number >
find the PO > match against what's left on it > recommend > a person approves > update the PO balance
and confirm it saved.

### Happy path: BrightDesk Supplies, part-billing PO-1007
- PO: 10 office chairs at $150 and 5 desks at $400 = $3,500 before tax
- Invoice: 6 chairs and 5 desks = $2,900 + 8% tax ($232) = $3,132
- Vendor name and item descriptions are worded slightly differently from our records
- Expected: recommended for approval, with every difference explained
- After approval: 4 chairs ($600 before tax) left on PO-1007

### Current build: Stages 2-4 together
Take the Harbor Paper invoice from upload to approval with a real Gemini reading and real checks, inside the
designed interface. Screens: dashboard, process invoice, live run, decision, invoice history, purchase orders,
vendors. Design references are in `docs/mockups/`.
- Calm finance product: side navigation, one accent colour, consistent status colours with text labels.
- Design empty, loading and error states. No fake data, fake delays or buttons that do nothing.
- Must work at laptop screen-share size and be usable on a phone. Do not copy Zamp's branding.
- Read only the uploaded PDF: never the file name, metadata or answer key. Show where each important value
  came from. Leave missing or unclear values blank and flag them.
- If Gemini fails or hits its limit: clear error, Retry button, never a recommendation to approve.
- Save the PDF and results in the database, because Render loses local files on restart.
- Test in a real browser with a real Gemini reading.

## Design decisions
- AI reads the invoice and helps match wording. Code does the maths and makes the recommendation.
- Missing or unclear information is flagged, never guessed.
- Only a person can approve or reject. The app does not make payments.
- For now, any failed check means "Needs review", with the reason, an owner and a specific question.
- If something breaks, show an error. Never recommend approval by default.
- Fictional data only. CSVs supply the starting POs and vendors; the database holds live balances.
  A "Reset demo" button restores the starting data.
- The exact-match invoice has its own vendor and PO, so it never uses up PO-1007.
- A differently worded vendor name passes only if the tax ID matches our records.
- "Needs review" invoices cannot be approved yet. Override rules come with the edge cases.
- Store vendor alternative names, bank details, phone, and PO quantity received, but build no checks on
  them yet.
- The live run view shows each check as it actually finishes, with real timings. Each check's result and
  evidence stay visible after the run.
- Every invoice prints bank details matching the vendor file. Extract and store them from Stage 2; do not
  check them yet.
- PO-1005 is a monthly service (4 visits a month, 3 months). The Stage 5 scan bills November only: 4 visits,
  $480 + $38.40 tax = $518.40, with the service period shown.
- PO-1009 stays open and unbilled. No happy-path invoice uses it.
- PO-1002 and PO-1011 keep identical item wording and price, for a later edge case.
- Extraction checks must work on scans, which have no text to search. Stage 2 tests one AI reading against
  two on scans and recommends one with evidence.
- Expected values and outcomes for test invoices live outside the app. App code must never read them.
- Stack: Python (FastAPI), Gemini API free tier, Neon Postgres, Render.
- The access code is included in the shared link. Never commit the code or the full link.
- Running costs stay at zero.
- API keys never go in chat, code, commits or logs. Use environment variables or a secrets store.

## Ways of working
- Work in stages. For each: explain the approach and trade-offs, build, test, and tell the user how to
  verify it. **Wait for approval before starting the next stage.**
- Explain decisions in plain business language, as to a non-technical buyer.
- Commit working code after each stage.
- Challenge the user's decisions when there is a better approach.
- Do not treat a "Proposed" item in `README.md` as decided until the user confirms it.

## Tests
Run `python -m pytest` with `TEST_DATABASE_URL` set to a local Postgres database. The tests wipe it.
