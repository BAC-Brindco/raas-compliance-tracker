-- Proposal for the Events Bot owners. Not applied. Apply only after approval (FLAGS F-07).
--
-- Purpose: let the RAAS compliance tracker read events_bot data for ten shared
-- sources without a second poller, through read-only views.
--
-- What it changes in events_bot: nothing. No table, column, index, grant or
-- policy in schema events_bot is touched. It adds one schema (events_bot_share),
-- seven views in it, and one NOLOGIN role (compliance_reader) with SELECT on
-- those views only.
--
-- Views are owned by the migration role and run with owner rights
-- (security_invoker = false, the default), so compliance_reader needs no
-- privilege on events_bot itself. events_bot has RLS off, so owner-rights views
-- return the same rows events_bot sees.
--
-- Run as the schema owner (postgres) in project nse-announcements.

begin;

create schema if not exists events_bot_share;
revoke all on schema events_bot_share from public;

-- Sources the tracker reuses. Changing this list is a new proposal.
create or replace view events_bot_share.shared_sources as
select unnest(array[
  'sebi_circ', 'sebi_pr', 'rbi_notif', 'rbi_pr', 'rbi_mpc',
  'cbdt', 'pib', 'prs', 'india_budget', 'bse_notices'
]) as source_id;

-- Every item of the shared sources, filtered and duplicate included.
create or replace view events_bot_share.items as
select i.id, i.ref, i.source_id, i.ext_id, i.url, i.url_norm, i.title,
       i.source_published_at, i.published_raw, i.first_seen_at, i.tier,
       i.status, i.dup_of, i.dup_rule, i.tags, i.meta
from events_bot.items i
where i.source_id in (select source_id from events_bot_share.shared_sources);

-- Per-item documents only (item pages, item PDFs, MPC and Budget documents).
-- Listing and feed snapshots are excluded: the tracker has no use for them.
create or replace view events_bot_share.documents as
select d.id, d.parent_id, d.source_id, d.doc_type, d.url, d.published_at,
       d.fetched_at, d.sha256, d.bytes, d.content_type, d.http_status,
       d.storage_key, d.text
from events_bot.documents d
where d.source_id in (select source_id from events_bot_share.shared_sources)
  and (
        d.doc_type like 'digest:%'
     or d.doc_type in ('pib:release', 'prs:bill', 'rbi:id_page', 'rbi:prid_page')
     or d.doc_type like 'rbi_mpc:%'
     or d.source_id = 'india_budget'
  );

-- Archived bytes for those documents only, so the tracker can hash and parse a
-- PDF events_bot already holds instead of fetching it again.
create or replace view events_bot_share.document_blobs as
select b.storage_key, b.sha256, b.bytes, b.gz
from events_bot.raw_blobs b
where b.storage_key in (select storage_key from events_bot_share.documents
                        where storage_key is not null);

-- Health of the shared sources, for stale-source alerts in the tracker.
create or replace view events_bot_share.source_health as
select h.source_id, h.last_attempt_at, h.last_success_at, h.last_new_item_at,
       h.consecutive_errors, h.last_status, h.last_error, h.updated_at
from events_bot.source_health h
where h.source_id in (select source_id from events_bot_share.shared_sources);

create or replace view events_bot_share.health_alerts as
select a.id, a.source_id, a.rule, a.detail, a.raised_at, a.cleared_at
from events_bot.health_alerts a
where a.source_id in (select source_id from events_bot_share.shared_sources);

-- Official publication calendar (MPC, FOMC, data prints). All rows: the tracker
-- links to these and never copies them.
create or replace view events_bot_share.events as
select e.id, e.ref, e.source_id, e.event_type, e.title, e.scheduled_at,
       e.window_start, e.window_end, e.calendar_url, e.status
from events_bot.events e;

-- Read-only role. NOLOGIN: the tracker's own login role is made a member of it
-- by the database owner once that role exists (see README, step 3).
do $$
begin
  if not exists (select 1 from pg_roles where rolname = 'compliance_reader') then
    create role compliance_reader nologin;
  end if;
end
$$;

grant usage on schema events_bot_share to compliance_reader;
grant select on all tables in schema events_bot_share to compliance_reader;

commit;

-- Rollback, if ever needed:
--   begin;
--   drop schema events_bot_share cascade;
--   drop role compliance_reader;
--   commit;
