# RAAS Compliance Tracker

Tracks Indian and offshore regulatory updates that affect the RAAS entities, keeps the verbatim text with
its reference number, URL and PDF hash, works out what supersedes what, and answers one pre-trade question:
may this entity hold this instrument, and which text says so.

Read first: `docs/OVERLAP_AUDIT.md` (what is reused, what is built here and why), `docs/FLAGS.md` (open
decisions and the default each one runs on) and `docs/PROGRESS.md`.

## How it runs

Everything is one command line, `python -m raas_compliance.cli`, called by the workflows in `.github/workflows`.

| Workflow | When (IST) | What |
|---|---|---|
| daily | 20:30 | Tier 1 sources, events_bot items through the views, graph, health, matrix |
| notes | 22:00 | Notes with the local model on the runner |
| weekly | Sunday 21:00 | Tier 2, including MCA and e-Gazette |
| monthly | 1st, 21:30 | Tier 3 |
| digest | Monday 09:15 | Health alerts and the weekly digest |
| backfill | on demand | One source at a time, resumable. Run `seeds` first |
| reachability | Monday 07:30 and on demand | One request per source from the runner, no database |
| ci | every push | Tests on recorded fixtures |

cron-job.org calls each workflow through `workflow_dispatch`. The schedules are a backup, because GitHub
turns schedules off after 60 days without a commit.

## Setup

1. Apply `migrations/0001_compliance_schema.sql` as the database owner. Create a login role that is a member
   of `compliance_app` and put its connection string in the `COMPLIANCE_DSN` secret.
2. Set the other secrets named in `.env.example`. Recipient and operator addresses are secrets, never files.
3. Run `backfill` with source `seeds`, then each Tier 1 source.
4. Set the repo variable `COMPLIANCE_LIVE` to `true` only after a dry run has been reviewed. Until then every
   send is written to the run's `outbox` artifact instead.

## Rules the code enforces

Verbatim text is extracted by code and never edited. Anything interpretive is marked as such and stays draft
until a person reviews it. A figure the source does not print is dropped. Requests are paced per host, check
robots.txt with the same client that fetches, and wait for events_bot on shared hosts. Only a local model is
used, and its answers are cached by input hash.
