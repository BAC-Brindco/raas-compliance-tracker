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

Nothing is committed yet, pending the commit identity.
