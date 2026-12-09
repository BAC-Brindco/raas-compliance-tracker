# Proposal to the Events Bot owners: read-only views for the compliance tracker

Status: draft, not applied. Waiting for Events Bot owner approval (FLAGS F-07).

## Why

The RAAS compliance tracker needs SEBI, RBI, CBDT, PIB, PRS, Budget and BSE items. events_bot already polls all of them every 15 minutes and keeps every item. A second poller would double the load on those hosts. So the tracker reads events_bot's data instead, through views, and never writes to it.

## What `0001_compliance_reader_views.sql` does

- Creates schema `events_bot_share` with seven views: `shared_sources`, `items`, `documents`, `document_blobs`, `source_health`, `health_alerts`, `events`.
- Limits items, documents, blobs and health to ten sources: sebi_circ, sebi_pr, rbi_notif, rbi_pr, rbi_mpc, cbdt, pib, prs, india_budget, bse_notices.
- Exposes only per-item documents and their bytes (1,572 documents, about 212 MB uncompressed today), never listing snapshots.
- Creates role `compliance_reader` (NOLOGIN) with USAGE on the new schema and SELECT on its views. Nothing else.

It changes no table, column, index, grant or policy in schema `events_bot`. Each view body was run as a plain SELECT on 9 Dec 2026 and returned 6,549 items, 1,572 documents, 10 health rows, 33 alerts and 40 events.

## Steps for the owner

1. Review the SQL.
2. Run it as `postgres` in project nse-announcements.
3. When the tracker's login role exists, run `grant compliance_reader to <tracker login role>`.
4. Rollback is at the end of the SQL file.

## Effect on events_bot

- **Load:** the tracker reads the views once a day at 20:30 IST. Queries filter on `source_id`, which the `items` unique key `(source_id, ext_id)` already covers.
- **Coupling:** a column rename in `items` or `documents` would break a view. Please treat the view column lists as a contract and tell the tracker before renaming.

## Second request: Budget (to follow as a separate patch)

`india_budget` polls only the Budget Speech and Budget at a Glance PDFs, from 15 Jan to 15 Feb. No Budget-day row exists in `events`. The tracker asks for two changes before 22 Jan 2027:

1. Add the Finance Bill and the Memorandum explaining its provisions to `india_budget`'s URLs.
2. Add a Budget-day calendar event.

A patch against `config/sources.d/` and `sources/india/budget.py` will follow if the owners agree. If neither change is merged by 22 Jan, the tracker makes a one-off Budget-day pull of those two PDFs only, and records it in its OVERLAP_AUDIT.

## Notes for the owners (not part of this proposal)

- `raw_blobs` grows by about 13 MB a day (about 0.4 GB a month) on a shared 2.07 GB project.
- `items.item_document_id` is never written, so the doc-hash dedupe rule in `core/dedupe.py` never fires.
