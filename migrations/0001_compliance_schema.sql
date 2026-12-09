-- RAAS Compliance Tracker: schema `compliance`.
-- RLS is on for every table and there is no policy for public, anon or authenticated.
-- The tracker connects as a login role that is a member of `compliance_app` (created
-- by the database owner, never in code). Only `compliance_app` has a policy.
-- Idempotent: safe to run twice.

begin;

create schema if not exists compliance;
revoke all on schema compliance from public;

do $$ begin
  if not exists (select 1 from pg_roles where rolname = 'compliance_app') then
    create role compliance_app nologin;
  end if;
  if exists (select 1 from pg_roles where rolname = 'anon') then
    execute 'revoke all on schema compliance from anon, authenticated';
  end if;
end $$;

grant usage on schema compliance to compliance_app;

-- Register: one row per regulatory document. ref_norm is the dedupe key (rule 6).
create table if not exists compliance.records (
  id                  bigserial primary key,
  source              text not null,
  ref_raw             text,
  ref_norm            text not null unique,
  aliases             text[] not null default '{}',
  doc_type            text not null,
  issue_date          date,
  effective_date      date,
  title               text not null,
  url                 text not null,
  pdf_url             text,
  pdf_sha256          text,
  storage_key         text,
  department          text,
  status              text not null default 'in_force'
                      check (status in ('in_force','amended','superseded','withdrawn','draft')),
  asset_class         text[] not null default '{}',
  entity_type         text[] not null default '{}',
  comment_deadline    date,
  text                text,
  page_count          int,
  events_bot_item_id  bigint,
  tier                smallint not null check (tier in (1,2,3)),
  first_seen_at       timestamptz not null default now(),
  updated_at          timestamptz not null default now(),
  meta                jsonb not null default '{}'
);
create index if not exists records_aliases_gin on compliance.records using gin (aliases);
create index if not exists records_source_date on compliance.records (source, issue_date desc);
create index if not exists records_first_seen on compliance.records (first_seen_at desc);

-- Supersession graph. Refs are ref_norm strings and may point at records not loaded yet.
create table if not exists compliance.links (
  id              bigserial primary key,
  from_ref        text not null,
  to_ref          text not null,
  relation        text not null check (relation in ('supersedes','amends','withdraws','consolidates','implements')),
  evidence_quote  text not null,
  evidence_page   int,
  method          text not null check (method in ('parsed','model','manual')),
  reviewed_by     text,
  reviewed_at     timestamptz,
  rejected        boolean not null default false,
  created_at      timestamptz not null default now(),
  unique (from_ref, to_ref, relation)
);
create index if not exists links_to on compliance.links (to_ref);

-- Only parsed links and reviewed links count. Model links stay draft until a person reviews them.
create or replace view compliance.effective_links as
  select * from compliance.links
  where not rejected and (method = 'parsed' or reviewed_at is not null);

create or replace view compliance.supersedes as
  select from_ref as ref_norm, array_agg(distinct to_ref order by to_ref) as supersedes
  from compliance.effective_links
  where relation in ('supersedes','withdraws','consolidates')
  group by from_ref;

create or replace view compliance.superseded_by as
  select to_ref as ref_norm, array_agg(distinct from_ref order by from_ref) as superseded_by
  from compliance.effective_links
  where relation in ('supersedes','withdraws','consolidates')
  group by to_ref;

-- Daily hashes of pages that change without a new circular (Master Directions, FAQs, master circulars).
create table if not exists compliance.snapshots (
  id             bigserial primary key,
  source         text not null,
  url            text not null,
  sha256         text not null,
  updated_as_on  date,
  fetched_at     timestamptz not null default now(),
  prev_sha256    text,
  changed        boolean not null default false,
  diff           text,
  text           text,
  storage_key    text
);
create index if not exists snapshots_url_time on compliance.snapshots (url, fetched_at desc);

-- Provision IDs so a renumbering (Income-tax Act 2025, Securities Markets Code) is a remap.
create table if not exists compliance.provisions (
  provision_id    text primary key,
  act             text not null,
  section         text not null,
  heading         text,
  valid_from      date,
  valid_to        date,
  replaced_by     text references compliance.provisions(provision_id),
  source_ref      text,
  evidence_quote  text,
  evidence_page   int,
  verified        boolean not null default false,
  verified_by     text,
  verified_at     timestamptz,
  created_at      timestamptz not null default now()
);

-- Entities carry labels, never personal names (rule 7).
create table if not exists compliance.entities (
  entity_id         text primary key,
  entity_type       text not null check (entity_type in ('LLP','TRUST','LRS','GIFT')),
  label             text not null,
  is_member         boolean,
  member_confirmed  boolean not null default false,
  offshore_route    text,
  net_worth_inr     numeric,
  net_worth_as_of   date,
  limits            jsonb not null default '{}',
  filings           jsonb not null default '[]',
  meta              jsonb not null default '{}',
  updated_at        timestamptz not null default now()
);

create table if not exists compliance.instruments (
  instrument_id  text primary key,
  label          text not null,
  asset_class    text not null,
  venue          text,
  origin         text not null,
  meta           jsonb not null default '{}'
);

-- Notes: five parts per record (and per entity where it applies).
create table if not exists compliance.notes (
  id                 bigserial primary key,
  ref_norm           text not null,
  entity_id          text,
  part               text not null check (part in ('says','means','action','citation','supersedes')),
  body               text not null,
  quote_page         int,
  is_interpretation  boolean not null,
  status             text not null default 'draft' check (status in ('draft','reviewed','rejected')),
  model              text,
  input_sha          text,
  version            int not null default 1,
  reviewed_by        text,
  reviewed_at        timestamptz,
  review_comment     text,
  created_at         timestamptz not null default now()
);
create unique index if not exists notes_key on compliance.notes (ref_norm, coalesce(entity_id, ''), part, version);

create table if not exists compliance.calendar (
  id            bigserial primary key,
  event_date    date not null,
  window_end    date,
  kind          text not null check (kind in ('filing','comment_window','publication','legislative','obligation')),
  title         text not null,
  ref_norm      text,
  entity_type   text[] not null default '{}',
  action        text,
  basis         text,
  confirmed     boolean not null default false,
  source        text not null,
  created_at    timestamptz not null default now(),
  unique (kind, title, event_date)
);

-- Pre-trade answer: entity by instrument, with citations.
create table if not exists compliance.matrix (
  entity_id      text not null,
  instrument_id  text not null,
  verdict        text not null check (verdict in ('allowed','allowed_with_conditions','not_allowed','unknown')),
  conditions     text,
  citations      text[] not null default '{}',
  basis_quote    text,
  basis_page     int,
  status         text not null default 'draft' check (status in ('draft','reviewed')),
  rule_id        text,
  computed_at    timestamptz not null default now(),
  reviewed_by    text,
  reviewed_at    timestamptz,
  primary key (entity_id, instrument_id)
);

-- Operations.
create table if not exists compliance.http_cache (
  url            text primary key,
  etag           text,
  last_modified  text,
  updated_at     timestamptz not null default now()
);

create table if not exists compliance.source_health (
  source              text primary key,
  last_run_at         timestamptz,
  last_success_at     timestamptz,
  last_new_record_at  timestamptz,
  consecutive_errors  int not null default 0,
  last_error          text,
  last_count          int,
  meta                jsonb not null default '{}'
);

create table if not exists compliance.health_alerts (
  id          bigserial primary key,
  source      text,
  rule        text not null,
  detail      text not null,
  raised_at   timestamptz not null default now(),
  cleared_at  timestamptz,
  notified_at timestamptz
);
create unique index if not exists health_alerts_open on compliance.health_alerts (coalesce(source, ''), rule) where cleared_at is null;

create table if not exists compliance.sends (
  id          bigserial primary key,
  kind        text not null,
  ref         text not null,
  status      text not null check (status in ('claimed','sent','dry_run','failed')),
  claimed_at  timestamptz not null default now(),
  sent_at     timestamptz,
  error       text,
  unique (kind, ref)
);

create table if not exists compliance.digests (
  id            bigserial primary key,
  week_start    date not null unique,
  subject       text not null,
  html          text not null,
  text          text not null,
  record_count  int not null,
  created_at    timestamptz not null default now()
);

create table if not exists compliance.llm_cache (
  task       text not null,
  model      text not null,
  input_sha  text not null,
  output     jsonb not null,
  ms         int,
  created_at timestamptz not null default now(),
  primary key (task, model, input_sha)
);

-- Resumable backfill: one row per chunk.
create table if not exists compliance.backfill_state (
  source     text not null,
  chunk      text not null,
  status     text not null check (status in ('done','failed')),
  records    int not null default 0,
  error      text,
  done_at    timestamptz not null default now(),
  primary key (source, chunk)
);

-- Blob store used when COMPLIANCE_STORAGE=db (the bucket is the default in production).
create table if not exists compliance.blobs (
  storage_key  text primary key,
  sha256       text not null,
  bytes        int not null,
  gz           bytea not null,
  created_at   timestamptz not null default now()
);

-- RLS on everywhere, one policy for compliance_app, nothing for anyone else.
do $$
declare t text;
begin
  foreach t in array array['records','links','snapshots','provisions','entities','instruments','notes','calendar',
                           'matrix','http_cache','source_health','health_alerts','sends','digests','llm_cache',
                           'backfill_state','blobs'] loop
    execute format('alter table compliance.%I enable row level security', t);
    if not exists (select 1 from pg_policies where schemaname = 'compliance' and tablename = t and policyname = 'app_all') then
      execute format('create policy app_all on compliance.%I to compliance_app using (true) with check (true)', t);
    end if;
  end loop;
end $$;

grant select, insert, update, delete on all tables in schema compliance to compliance_app;
grant usage, select on all sequences in schema compliance to compliance_app;
-- Views run with the owner's rights by default. security_invoker makes RLS apply to the caller.
alter view compliance.effective_links set (security_invoker = true);
alter view compliance.supersedes set (security_invoker = true);
alter view compliance.superseded_by set (security_invoker = true);

-- Private bucket for PDFs, keyed by SHA-256. Only where Supabase Storage exists.
do $$ begin
  if exists (select 1 from information_schema.schemata where schema_name = 'storage') then
    insert into storage.buckets (id, name, public) values ('compliance-docs', 'compliance-docs', false)
    on conflict (id) do nothing;
  end if;
end $$;

create table if not exists compliance.schema_migrations (
  version text primary key,
  applied_at timestamptz not null default now()
);
alter table compliance.schema_migrations enable row level security;
do $$ begin
  if not exists (select 1 from pg_policies where schemaname = 'compliance' and tablename = 'schema_migrations' and policyname = 'app_read') then
    create policy app_read on compliance.schema_migrations for select to compliance_app using (true);
  end if;
end $$;
grant select on compliance.schema_migrations to compliance_app;
insert into compliance.schema_migrations (version) values ('0001') on conflict do nothing;

commit;
