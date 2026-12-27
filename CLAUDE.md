# Invoice processing: PDF to decision

Case study build (PS-1). An AP team member uploads a vendor invoice PDF, watches each check run, and gets
a recommendation with reasons. It must process real files. No simulated steps, canned results or fake delays.

Assumptions, proposals and open questions live in `README.md`. Keep it current when a decision changes.

## Current scope
The five happy-path invoices and four levels of edge cases are built (see `README.md` for the rules). **The happy
path must never change.** If a new rule conflicts with it, stop and tell the user. Agree new edge cases with the user
before building them.

Flow: upload > read > company > vendor > bank details > totals and tax > find the PO > match > repeat check >
recommend > a person resolves problems and decides > update the PO balance and confirm it saved.

### Happy path: BrightDesk Supplies, part-billing PO-1007
- PO: 10 office chairs at $150 and 5 desks at $400 = $3,500 before tax
- Invoice: 6 chairs and 5 desks = $2,900 + 8% tax ($232) = $3,132
- Vendor name and item descriptions are worded slightly differently from our records
- Expected: recommended for approval, with every difference explained
- After approval: 4 chairs ($600 before tax) left on PO-1007

### Interface rules
- Calm finance product: side navigation, one accent colour, consistent status colours with text labels.
- Design empty, loading and error states. No fake data, fake delays or buttons that do nothing.
- Must work at laptop screen-share size and be usable on a phone. Do not copy Zamp's branding.

### Where things are
- `app/gemini.py` is the only code that talks to AI. `app/reading.py` turns its answer into trusted values.
- `app/checks.py` holds every rule. `app/runs.py` runs them in the background and saves each step.
- `app/decisions.py` records decisions and resolutions, and updates the PO balance, re-checking everything first.
- `app/messages.py` drafts messages to copy. `app/templates/_visuals.html` pictures each kind of problem.
- `tests/edge_cases.json` holds the expected results, written before the rules.

## Design decisions
- AI reads the invoice and helps match wording. Code does the maths and makes the recommendation.
- Missing or unclear information is flagged, never guessed.
- Only a person can approve or reject. The app does not make payments.
- Any problem means "Needs review", with evidence, the rule, an owner, a specific question and a next step. Show every
  problem, most serious first. Resolving one must not hide or unlock another.
- Rules are general: nothing in the app may name a particular file, vendor, PO or invoice number.
- If something breaks, show an error. Never recommend approval by default.
- Fictional data only. CSVs supply the starting POs and vendors; the database holds live balances.
  A "Reset demo" button restores the starting data.
- The exact-match invoice has its own vendor and PO, so it never uses up PO-1007.
- A differently worded vendor name passes only if the tax ID matches our records.
- Held invoices can be approved only through the agreed resolution for that problem. Never add a general override.
- Don't build a "Waiting for vendor" status, linked corrected copies or "This is an invoice, continue checks".
- The app never sends messages and never updates vendor records from an invoice.
- Vendor alternative names and PO quantity received are stored, but no check uses them.
- The live run view shows each check as it actually finishes, with real timings. Each check's result and
  evidence stay visible after the run.
- PO-1005 is a monthly service (4 visits a month, 3 months). The Stage 5 scan bills November only: 4 visits,
  $480 + $38.40 tax = $518.40, with the service period shown.
- Samples must not affect each other in any order, except where the gallery says another must be approved first.
- Changing a starting data file resets the live demo once, automatically, at the next start.
- The AI sees page images only: never the file name, PDF metadata or answer key. Each value keeps where it was
  printed.
- One AI reading per invoice. For PDFs with text, key values must also be found in that text. For scans, the
  reviewer confirms the invoice number against a close-up before approving.
- If Gemini fails or hits its limit, try the one backup model and show which model was used. If both fail: clear error,
  Retry button, never a recommendation to approve.
- PDFs and results are saved in the database, because Render loses local files on restart.
- The reviewer's name is always required; a reason is required only to reject.
- Reset demo also clears invoices and saved PDFs.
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
Run `python -m pytest` with `TEST_DATABASE_URL` set to a local Postgres database. The tests wipe it. They fake
Gemini. After changing the reading, also run
`python -m tests.live_check` and `python -m tests.happy_path compare`, which use the real one. Don't delete, loosen or
rewrite an existing test without telling the user which one and why.
