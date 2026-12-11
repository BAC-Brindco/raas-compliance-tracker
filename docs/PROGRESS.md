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
- 168 tests pass on recorded fixtures.
- End to end against a throwaway local Postgres 18, logged in as a member of `compliance_app` (not the owner): migrate, seeds, Tier 1 run on IFSCA and FIU-IND, provisions, matrix, calendar, notes without a model, digest dry run.
- Seeds loaded from the live sites: F1, F4, F5b, F6, F7a, F7b and F9 pass the check. F2 has no text layer (F-16). F5a was found at its own notification page after the FEMA page turned out not to list it. F3 has no official URL yet. F8 waits for the views (F-07).
- Every matrix anchor is found verbatim in the recorded RBI texts. The number guard drops a figure the source does not print.

**Not verified**
- Playwright renders of MCA and e-Gazette were tested against a local mock only. The plain-client walk of e-Gazette was tested live up to result page 1.
- The local model step, because no model runs on this machine.

**Blocked**
- events_bot views (F-07).
- CDSL from GitHub runners (403) and DEA from runners (connection refused, e-Gazette fallback), F-25.

## 10 Dec 2026: RBI decision (F-21)

- The operator chose to treat RBI as publishing no robots rules, with events_bot as the fallback, and to keep whichever gives more information.
- `config/hosts.yaml`: `robots_unreadable: allow` on the four RBI hosts. Only an unreadable robots.txt is affected. A readable one is still obeyed, and other hosts still treat unreadable as disallowed.
- `reuse.py`: when the direct fetch of a shared item fails, the page bytes events_bot archived are used, and the record notes `bytes_from: events_bot`. A shared host busy with no archive now defers the source instead of storing a record without text.
- Fixed: an A.P. (DIR) circular took the FEMA notification number it quotes as an alias, so FEMA 401/2026-RB (F5a) merged into A.P. (DIR) 9 (F5b). A FEMA number is now an alias only of a FEMA notification.
- Live run from this machine, all five RBI sources: rbi_fema 15 new, rbi_drafts 15 new, rbi_md 3 refreshed (F-24 closed), rbi_faq 2 new, rbi_withdrawn 1 new, no errors, 40 requests. Every record has text.
- Seeds: F5a now passes. Passing: F1, F4, F5a, F5b, F6, F7a, F7b, F9.
- Matrix after the RBI FAQ loaded: 170 allowed with conditions, 76 not allowed, 48 unknown (was 252 unknown).
- 168 tests pass.

## 10 Dec 2026: BAC Supabase

- The operator named the BAC Supabase project (nse-announcements) as the tracker's database.
- Migration 0001 applied there. It creates schema `compliance`, role `compliance_app` (no login), RLS policies and the private bucket `compliance-docs`. Nothing in `events_bot`, `raas_macro` or `morning_brief` was touched.
- Login role `compliance_tracker`, a member of `compliance_app` only. The password was generated on the operator machine and only its SCRAM hash was sent to the database. The plain value went straight into the `COMPLIANCE_DSN` GitHub secret and the repo's ignored `.env`, never into a log.
- Connection goes through the Supabase session pooler (`aws-1-ap-northeast-2`, port 5432), because GitHub runners have no IPv6 for the direct host.
- `migrate` as the tracker role reports nothing new. Seeds loaded into Supabase: the same eight pass as on the test database.
- Document bytes go to the `compliance.blobs` table (`COMPLIANCE_STORAGE=db`). Watch the project's database size.
- First daily run on GitHub against Supabase was cancelled at the 60 minute job limit (empty database, every item new). Added `--budget-minutes` (daily 40, weekly 65, monthly 90) and a progress line per source. The rerun passed in 36 minutes: 522 requests, IFSCA 184 new, NSE master circulars 13 new, OFAC 10 new, matrix 294 cells, no health alerts.
- Scanned PDFs (F-16) were fetched again on every run because "complete" meant "has text". A record with archived bytes and no text layer now counts as complete.

## 11 Dec 2026: cron-job.org triggers, notes fix

- GitHub's schedule skipped the 10 Dec 20:30 IST daily run. cron-job.org now dispatches all five workflows at the minute (`tools/cronjob_setup.py`): daily 9055295, notes 9055296, weekly 9055298, monthly 9055300, digest 9055301. The GitHub schedules stay as a backup. The jobs use a token scoped to this repo, kept in the ignored `.env.cronjob-token`. A test dispatch of digest passed.
- The first notes run with real records failed on its second model call: `max_tokens=320` cut the answer off and llama-server returned empty content. Now 640 tokens, a model failure leaves that record pending and the run goes on (stops after three in a row), `--budget-minutes 120`, and a non-JSON reply names its `finish_reason`. 173 tests pass.
