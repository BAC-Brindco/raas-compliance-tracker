# Progress

## 9 Dec 2026: Phase A, overlap audit

**Built**
- `docs/OVERLAP_AUDIT.md`
- `docs/proposals/events_bot/` (views migration and README)
- `docs/FLAGS.md`

**Verified**
- Read-only SQL on nse-announcements: schema and table sizes, row counts by source and status, date ranges, document types, grants, roles and the bucket list.
- Each proposed view body was run as a plain SELECT. Nothing was applied.
- Source code and workflows read in every folder of `Z:\Data Pipelines`, the `Z:\` root projects and `D:\01_Live`.
- `schtasks` checked.
- events_bot HEAD `5283ce2`, working tree clean.

**Open**
- Approval to start Phases B to D.
- events_bot view approval.
- `COMPLIANCE_DSN`.
- Commit identity.
- Open questions in OVERLAP_AUDIT section 6.

Committed as `09e9140` once the commit identity was set (F-13).

## 9 Dec 2026: Phases B to D, code complete

**Built**
- B1 to B5: scaffold, `compliance` schema with RLS and the `compliance_app` role, vendored events_bot core (commit `1d08082`, see `VENDORED.md`), polite HTTP client, ref normaliser, Tier 1 adapters (SEBI, RBI, DEA, IFSCA, FIU-IND).
- B3: reader for events_bot items through the proposed views. It reports "views not applied" until F-07 is approved.
- B6: seed loader and check (`config/seeds.yaml`), resumable chunked backfill.
- B7: `cli reach` and the reachability workflow.
- C1 to C6: supersession graph, provisions, entities, notes in five parts with a review command, pre-trade matrix (6 entities by 49 instruments), calendar, weekly digest.
- D: NSE, NSE IX, India INX, NSDL, CDSL, AMFI, Federal Register, OFAC, SEC, IRS, FATF (through FinCEN), MCA, e-Gazette, ED, SEBI guidance and orders.
- Workflows: daily, weekly, monthly, notes, digest, backfill, reachability, ci.

**Verified**
- 162 tests pass on recorded fixtures.
- End to end against a throwaway local Postgres 18, logged in as a member of `compliance_app` (not the owner): migrate, seeds, Tier 1 run on IFSCA and FIU-IND, provisions, matrix, calendar, notes without a model, digest dry run.
- Seeds loaded from the live sites: F1, F4, F5b, F6, F7a, F7b and F9 pass the check. F2 has no text layer (F-16). F5a was found at its own notification page after the FEMA page turned out not to list it. F3 has no official URL yet. F8 waits for the views (F-07).
- Every matrix anchor is found verbatim in the recorded RBI texts. The number guard drops a figure the source does not print.

**Not verified**
- Nothing has run on a GitHub runner yet. The reachability workflow is the first thing to run.
- Playwright renders of MCA and e-Gazette were tested against a local mock only. The plain-client walk of e-Gazette was tested live up to result page 1.
- RBI Reporting Master Direction page id (F-24). The snapshot now fails if the page lacks its own MD number.
- The local model step, because no model runs on this machine.

**Blocked**
- `COMPLIANCE_DSN` for the shared database. The migration has not been applied there.
- events_bot views (F-07).
- From this machine only: RBI answers 418 and rbidocs serves a challenge page after the day's probing (F-21).
