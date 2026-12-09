# RAAS Compliance Tracker: Overlap Audit (Phase A)

Read-only audit, 9 Dec 2026. Nothing outside this repo was changed. Facts come from source code, workflow files, Task Scheduler and read-only SQL on the Supabase project `nse-announcements` (ref `wbsknoqsxgyasirbbpju`). Secret values and recipient addresses are not recorded. UNVERIFIED marks anything not confirmed from code or data.

## 0. Corrections to the 7 Dec manual check

| 7 Dec note | What the audit found |
|---|---|
| events_bot keeps about 5,000 rows for shared sources | `events_bot.items` holds 10,844 rows over 41 sources. The 10 sources in scope here hold 6,549, of which about 5,065 are status `filtered`. Filtered and duplicate items are kept, with a row in `filtered_items`. |
| No per-item PDF is kept | `item_document_id` is never written by any code, true. `document_id` on every item points at the listing or feed snapshot, not the item. A per-item page or PDF exists only for items compiled into a digest (SEBI 40 PDFs, RBI 127 pages, PIB 453 pages), linked through `documents.parent_id` and not through the item. RBI PDFs are never downloaded. |
| History starts 6 Oct 2026 | Correct for RBI (`raw_blobs` first row 6 Oct). SEBI, PIB and NSE start 7 Oct, CBDT and BSE 8 Oct, PRS 27 Nov. No source is backfilled past its feed depth. |
| SEBI consultation papers are polled | Yes, but inside source `sebi_circ` (`meta.feed = consultation`), not a separate source. |
| Reference numbers | Not stored anywhere. `meta.number` is empty on every SEBI circular. RBI items carry only the page Id. `digest/select.py:reference()` parses refs at digest time but does not persist them. |
| Repo public, schema events_bot | Confirmed: BAC-Brindco/events-bot is PUBLIC. Schema has no RLS, no grants beyond owner, and no roles or views. It is not exposed through PostgREST (anon and authenticated have no USAGE). |
| raas_fx_macro Saturday 08:00, Events Bot weekly Saturday 09:00 | Confirmed. |
| nse-announcements about 2 GB | Database 2.07 GB: public 1.26 GB, events_bot 738 MB (raw_blobs 699 MB), raas_macro 68 MB, morning_brief 0.2 MB. Storage bucket `magazines` holds 858 MB more. |

## 1. Inventory

### 1.1 Systems that touch regulatory sources or the matrix

| System | Purpose | Hosts and endpoints | Cadence (IST) | Storage | Keeps | Outputs | Hosting | Status |
|---|---|---|---|---|---|---|---|---|
| events_bot | Macro and regulatory event alerts and digests | sebi.gov.in listing `sid=1&ssid=7` (circulars), `sid=4&ssid=38` (consultations), `sid=6&ssid=23` (press). rbi.org.in `notifications_rss.xml`, `pressreleases_rss.xml`, `Annualpolicy.aspx`, rbidocs. incometaxindia.gov.in Liferay search POST. pib.gov.in `allRel.aspx`, RssMain. prsindia.org/billtrack. indiabudget.gov.in speech and at-a-glance PDFs. api.bseindia.com notices. nseindia.com `/api/reportASM`, `/api/reportGSM`. Plus 30 other India and US sources | `tick` every 15 min. Digests Mon to Fri 18:30, Tue to Sat 07:00, Sat 09:00. Calendars 00:00, 06:00, 12:00, 18:00 | Schema `events_bot` (14 tables). Bytes gzipped in `raw_blobs` | All items, filtered included. Listing bytes always. Item bytes only when digested | Email, recipients secret `EVENTS_BOT_RECIPIENTS`, ops `EVENTS_BOT_OPERATOR_EMAILS` | Actions, PUBLIC repo BAC-Brindco/events-bot, HEAD `5283ce2` | Live |
| raas_fx_macro | Weekly Macro Review PDF and workbook | financialmodelingprep.com/stable, publicreporting.cftc.gov, api.frankfurter.dev, stooq.com | Sat 08:00 | Schema `raas_macro` (8 tables) | 44 assets of daily closes, FMP calendar, COT | Email, `RAAS_MAIL_TO` (live), operator draft | Actions, PRIVATE repo BAC-Brindco/raas-fx-macro | Live (draft mode by default) |
| bac_morning_brief | Daily pre-market brief | nseindia.com holiday-master, secban, ASM, fiidii. nsearchives bhavcopy. niftyindices. FMP. No regulator hosts | Mon to Fri 08:00 (dispatch). Cron 08:00, 08:30, 09:00 gated off | Schema `morning_brief` | n/a | Email, `BRIEF_MAIL_TO`, `REPORT_RECIPIENTS` | Actions, PRIVATE BAC-Brindco/morning-brief | Live by dispatch. Weekend brief skipped |
| nse-surveillance-pipeline | Deals, ASM, GSM, T2T, PIT, holidays | nseindia.com `/api/snapshot-capital-market-largedeal`, `/api/historical/cm/*`, `/api/reportASM`, `/api/reportGSM`, `/api/corporates-pit`, `/api/holiday-master`. nsearchives CSVs. screener.in. web.archive.org | Scrape Tue to Sat 00:00, 08:00, 14:00. Report Mon to Sat 08:00, 09:30, 10:30. Weekly Sat 10:00. Security master Sun 02:00 | public schema tables (asm_list, gsm_list, pit_disclosures, deals, nse_trading_holidays) | All rows | Email `REPORT_RECIPIENTS` | Actions, PUBLIC BAC-Brindco/nse-pipeline | Live |
| nse-announcements-pipeline | NSE corporate announcements | nseindia.com `/api/corporate-announcements`, board meetings, event calendar, corporate actions. nsearchives bhavcopy | Scrape Mon to Fri 09:00, 11:00, 13:30, 16:00, 18:30. Report Mon to Sat 08:00 (fallbacks 08:30, 09:00) | public.corporate_announcements etc. | Metadata and attachment URLs, no PDFs | Email `REPORT_RECIPIENTS` | Actions, PUBLIC BAC-Brindco/nse-announcements | Live |
| nse-bse-disclosures and four single-dataset pipelines | Company filings (not circulars) | nseindia.com and api.bseindia.com corporate endpoints | Weekly local task NSE_Weekly_Update (Fri 00:00) | SQLite on Z: plus Supabase mirrors | All, PDFs on Z: | Weekly summary email | Local | Live weekly, backfill dormant |
| momentum_tracker | Momentum scanner and dashboard | api.kite.trade instrument dumps (NSE, BSE, NFO, CDS, MCX), GDELT, CNBC, Yahoo. NSDL via nsdl-fpi | Live scan every 15 min in market hours, daily 16:30, nsdl-flows 19:30 | Schemas `mkt`, `momentum` (separate Supabase project, UNVERIFIED which) | Instrument master 4,631 seed rows | Email | Actions, PRIVATE BAC-Brindco/momentum-tracker | Live |
| nsdl_fpi | FPI and DII flow statistics | www.fpi.nsdl.co.in only | Runs inside momentum nsdl-flows | Local files | n/a | none | PUBLIC BAC-Brindco/nsdl-fpi | Live |
| sec-13f-tracker | 13F filings of top managers | data.sec.gov, www.sec.gov Archives, api.openfigi.com | cron-job.org Tue to Sat 05:00 | Parquet in git | 9 quarters | Email `ALERT_RECIPIENTS` | Actions, PRIVATE | Live |
| congress-trades-tracker | House and Senate PTRs | disclosures-clerk.house.gov, efdsearch.senate.gov | cron-job.org Tue to Sat 05:05 | CSV in git | All | Email `ALERT_RECIPIENTS` | Actions, PRIVATE | Live |

### 1.2 Systems with no overlap

analyst-reports (Telegram, weekly task), blue_tokai_universe (done), coverage-report, disclosure-labelling, dukascopy_fx, ir-harvest-pipeline, ir-registry, news-brief-pipeline (not deployed), news-video-research (dormant), nse-market-insights-pipeline (NSE research PDFs, dormant), telegram-books-pipeline, telegram-magazines-pipeline (bucket `magazines`), video-research-papers, whatsapp-delivery (not live), nse_eod_pipeline (Actions disabled for inactivity, local task failing), nse-eod-pipeline-standalone (dormant fork), nse_fo_pipeline (one-off), momentum_backtest, bbg_ticks, company_archives, the five `Z:\nse_*` stores, outlook-mcp, BAC_Interview_Ledger. Local Task Scheduler jobs run strategy desks, WIZER and the weekly NSE and analyst jobs. None touches a regulator host.

## 2. Overlap matrix (one row per SOURCE_MAP row)

Decision key: REUSE reads events_bot through the proposed read-only views. EXTEND needs a change in another system (proposal written). BUILD is a new adapter here. DROP is not built, with the reason.

### A. Indian regulators and government

| # | Source map row | Existing fetcher | Endpoint, cadence, completeness, depth | Decision | Why |
|---|---|---|---|---|---|
| A1 | SEBI circulars | events_bot `sebi_circ` (feed circulars) | Listing `sid=1&ssid=7`, every 15 min, all items kept, no ref no., no PDF unless digested. 83 items, published from 10 Jun 2026, seen from 7 Oct | REUSE, plus BUILD backfill | Polling is covered. The tracker fetches each item's detail page and PDF (B3) to get ref no. and hash. Pre-Oct history comes from a one-off backfill of the same listing, chunked |
| A2 | SEBI master circulars | none | n/a | BUILD | No system polls the Master Circulars sub-section |
| A3 | SEBI regulations and gazette notifications | none | n/a | BUILD | Not polled anywhere |
| A4 | SEBI consultation papers | events_bot `sebi_circ` (feed consultation) | Listing `sid=4&ssid=38`, every 15 min, 32 items | REUSE | Comment deadline is parsed by the tracker from the PDF |
| A5 | SEBI board outcomes and press releases | events_bot `sebi_pr` | Listing `sid=6&ssid=23`, every 15 min, PR No. stored in `meta.number`, 46 items | REUSE | Covered. Board outcomes are tagged |
| A6 | SEBI FAQs and informal guidance | none | n/a | BUILD (Tier 2) | Not polled |
| A7 | SEBI enforcement orders | none | n/a | BUILD (Tier 3, Phase D) | Not polled. Keyword filter at ingest |
| A8 | RBI FEMA notifications | none dedicated | FEMA regulations reach `rbi_notif` only when RBI also posts them as notifications. Not guaranteed | BUILD | `Bs_FemaNotifications.aspx` is not polled anywhere |
| A9 | RBI A.P. (DIR Series) circulars | events_bot `rbi_notif` | RSS every 15 min with ID-gap backfill, curl_cffi, all items kept. 65 items from 1 Oct 2026 | REUSE, plus BUILD backfill | Ref no. parsed by the tracker from the item page. Pre-Oct history by one-off backfill of `NotificationUser.aspx?Id=N` |
| A10 | RBI Master Directions (FEMA) | none | events_bot only tags titles `rbi:master_direction` | BUILD (snapshot) | Page hashing and "Updated as on" detection exist nowhere |
| A11 | RBI draft directions | none | n/a | BUILD (Tier 2) | Not polled |
| A12 | RBI FAQs and Alert List | none | n/a | BUILD (snapshot) | Not polled |
| A13 | RBI MPC statements | events_bot `rbi_mpc` | Scheduled window capture, pages and PDFs on MPC days. 3 MPC events to 5 Feb 2027 | REUSE | Statement on Developmental and Regulatory Policies is captured as an `rbi_mpc:page` document. Tracker reads it from the documents view |
| A14 | RBI press releases and circulars withdrawn | events_bot `rbi_pr` | RSS every 15 min, 429 items, 365 filtered but kept | REUSE (press), BUILD (Circulars Withdrawn) | The withdrawn list feeds supersession and is not polled anywhere |
| A15 | DEA gazette notifications | none | events_bot gets DEA only through RBI and PIB echoes | BUILD | dea.gov.in is not polled |
| A16 | e-Gazette | none (events_bot dropped it, F-12) | n/a | BUILD (Phase D, Playwright, confirmation only) | Not polled |
| A17 | CBDT | events_bot `cbdt` | Liferay search POST, 3 blueprints of 20 newest each, curl_cffi. 95 items, published from 23 Mar 2026 | REUSE, plus BUILD backfill | Depth is 20 per type, so history before Oct needs a paged one-off backfill through the same API. incometax.gov.in latest-news is not polled, and is left out (CBDT notifications cover it) |
| A18 | FIU-IND | none | n/a | BUILD, PIB fallback via REUSE `pib` | Not polled anywhere |
| A19 | IFSCA | none | n/a | BUILD | Not polled anywhere |
| A20 | MCA | none | n/a | BUILD (Phase D, Playwright) | Not polled anywhere |
| A21 | Parliament and PRS | events_bot `prs` | billtrack, weekly route, 985 items from 27 Nov | REUSE | sansad.in is left out. PRS billtrack covers bill status |
| A22 | Union Budget | events_bot `india_budget` | Speech and Budget at a Glance PDFs, polled only 15 Jan to 15 Feb. No Finance Bill or Memorandum. No Budget event in `events` | REUSE, plus EXTEND | Proposal: add Finance Bill and Memorandum PDFs to `india_budget` and a Budget-day event. If not merged by 22 Jan, the tracker makes a one-off Budget-day pull of those two PDFs only, recorded here |
| A23 | Enforcement Directorate | none | n/a | BUILD (Phase D) | Not polled |
| A24 | PIB (Finance) | events_bot `pib` | allRel and RSS every 15 min, 2,990 items, 2,850 filtered but kept | REUSE | Tracker filters to Finance, FIU and DEA itself |

### B. Exchanges, clearing corporations, depositories, GIFT City

| # | Source map row | Existing fetcher | Endpoint, cadence, completeness, depth | Decision | Why |
|---|---|---|---|---|---|
| B1 | NSE exchange circulars | none (events_bot maps `/api/circulars` but has no adapter) | n/a | BUILD (Phase D) | Vendor the `NSESession` cookie bootstrap from nse-surveillance-pipeline. nsearchives PDF archive as fallback |
| B2 | NSE circulars for members | none | n/a | BUILD, same adapter as B1 | MEMBER tag |
| B3 | BSE notices and circulars | events_bot `bse_notices` | api.bseindia.com, today and yesterday, every 15 min. 1,854 items, 1,784 filtered but kept. ext_id `notice:YYYYMMDD-N` is the BSE ref. URL is the PDF | REUSE | Tracker hashes the PDF. Pre-Oct history from the open-source index (D5) only if needed |
| B4 | MCX and MCXCCL | none | n/a | BUILD (Phase D) | Commodity sleeve trades MCX GOLDTEN and CRUDEOILM |
| B5 | NCDEX | none | n/a | DROP for v1 | No book holds NCDEX contracts. Re-open if an agri sleeve is added |
| B6 | NSE Clearing and ICCL | none | Published through NSE and BSE feeds | No separate adapter | Comes in through B1 (CMPT and CMTR prefixes) and B3 |
| B7 | NSDL | none. nsdl_fpi hits `fpi.nsdl.co.in` (FPI statistics), a different host | n/a | BUILD (Phase D) | nsdl.com circulars are not polled |
| B8 | CDSL | none | n/a | BUILD (Phase D) | Not polled |
| B9 | AMFI | none (morning brief lists AMFI as planned C03, not built) | n/a | BUILD (Phase D, Tier 3) | Tell the brief owners, so it is not built twice |
| B10 | NSE IX | none | n/a | BUILD (Phase D) | Not polled |
| B11 | India INX | none | n/a | BUILD (Phase D, Tier 3) | Not polled |

### C. Offshore

| # | Source map row | Existing fetcher | Endpoint, cadence, completeness, depth | Decision | Why |
|---|---|---|---|---|---|
| C1 | US Treasury OISP, Federal Register | none (events_bot reachability list only) | n/a | BUILD (Phase D) | Federal Register API, 31 CFR Part 850 |
| C2 | OFAC | events_bot `treasury_press` drops routine OFAC items (kept as filtered). No SDN list | n/a | BUILD (Phase D) | SDN list diff and Recent Actions are not fetched anywhere |
| C3 | SEC | sec-13f-tracker hits www.sec.gov and data.sec.gov for 13F only | n/a | BUILD (Phase D, Tier 3) | Press and rulemaking RSS are not fetched. Shares the host, see Section 3.4 |
| C4 | IRS | none | n/a | BUILD (Phase D, Tier 3) | Not polled |
| C5 | FINRA and broker notices | none | n/a | DROP until mailbox access is approved | Needs inbox parsing |
| C6 | FATF | none | n/a | BUILD (Phase D, Tier 3) | Not polled |

### D. Secondary sources (cross-check only)

| # | Source map row | Decision | Why |
|---|---|---|---|
| D1 | TaxTMI | DROP for v1, named fallback under F-06 | events_bot listing polling makes it unnecessary while sebi.gov.in is reachable |
| D2 | TaxGuru, Taxmann, CorpLawUpdates | DROP | Cross-check by a person, not scraped |
| D3 | Law-firm alerts | DROP | Email subscriptions. Interpretation, not authority |
| D4 | ICSI monthly updates | DROP for v1 | Revisit after Phase D as a monthly completeness check |
| D5 | Open-source circular index | BUILD (backfill loader only) | Exchange history seed for B1 and B3 before Oct 2026. Every link is verified against the primary host |

Totals over 46 rows (A14 counts on both sides): REUSE 11 (A1, A4, A5, A9, A13, A14 press, A17, A21, A22, A24, B3), of which A1, A9 and A17 also get a one-off backfill. EXTEND 1 (A22). BUILD 29. DROP 6. No separate adapter 1 (B6).

## 3. Other overlaps

### 3.1 Calendars

| Calendar | Holds | Use here |
|---|---|---|
| `events_bot.events` | FOMC (11 to Dec 2027), RBI MPC (3 to 5 Feb 2027), India data prints (CPI, WPI, IIP, GDP, ICI), US prints | Publication events. Read through the view. Not copied |
| `raas_macro.calendar` | FMP economic calendar, 8,655 rows | Not used. Rule: publication events come from events_bot |
| NSE trading holidays | `public.nse_trading_holidays` (surveillance), morning brief `nse_calendar.py` | Read-only for business-day arithmetic on filing deadlines (for example T+N) |
| Gap | No Budget-day event exists anywhere | Covered by the A22 proposal |

The tracker's own `calendar` table holds only filing deadlines and comment windows (SOURCE_MAP Section E), each unconfirmed until AJA confirms it.

### 3.2 Instrument lists for the pre-trade matrix

| Matrix block | Source chosen | Where | Count |
|---|---|---|---|
| FX and macro (first) | Macro Review asset list | `raas_macro.prices` distinct `asset`, defined in `raas_macro/spec.py` | 44: 32 FX pairs (4 INR pairs: USDINR, EURINR, GBPINR, JPYINR, and 28 crosses without INR), 8 indices, GOLD, SILVER, USOIL, VIX |
| MCX commodities | APEX-4 commodity sleeve | `D:\Strategy_3\apex\live4.py` `MCX_CONTRACTS` | 2: GOLDTEN, CRUDEOILM. Lot sizes from the Kite MCX dump |
| IBIT and US ETFs | none exists | n/a | Seed file needed (open question 4) |
| VDA (crypto) | none exists | n/a | Seed file needed (open question 4) |
| Indian equities and F&O | `mkt.instrument` (momentum tracker) | Supabase | Out of scope for v1. The matrix answers by asset class for listed Indian equities |

No new master list is created. The matrix stores instrument keys that point back to these sources, plus a small `config/instruments_offshore.yaml` for the two blocks with no existing list.

### 3.3 Shared code

| Need | Source | Plan |
|---|---|---|
| Fetch (conditional GET, truststore, curl_cffi, bot-page rejection, byte archive) | events_bot `core/fetch.py`, `core/archive.py` | Vendor at commit `5283ce2178561084491b51e287ab803c4ac7cea5`, recorded in `docs/VENDORED.md` |
| Dedupe | events_bot `core/dedupe.py` | Vendor for URL and title rules. The ref_norm key is new code here |
| Source health and alerts | events_bot `ops/health.py`, `db.py` health methods | Vendor |
| Digest render and email | events_bot `deliver/email.py`, `deliver/interface.py` (dry_run and live modes, claim-before-send) | Vendor. House font and text rules added here |
| Number guard | events_bot `extract/guard.py` | Vendor. Note it has never run in production, so it gets fresh tests here |
| LLM client and cache | events_bot `llm/client.py`, `tick.yml` llama.cpp block (build b11460, Qwen3-4B Q4_K_M default, `vars.LLM_GGUF`) | Vendor. Cache key (task, model, input_sha) |
| Reachability | events_bot `harness/reachability.py` | Copy and point at the source-map URLs (B7) |
| NSE cookie bootstrap | nse-surveillance-pipeline `scrapers/nse_session.py` `NSESession` | Vendor for Phase D. Two other versions exist (morning brief `NSEFetcher`, nse_eod `NSESession.warm`). This one is the most complete |
| Throttle reference | congress-trades-tracker `tracker/http.py` `Throttled` | Pattern only |

### 3.4 Same-host load

Rule 5 allows at most 1 request per second per host across all systems. events_bot enforces a 1.1 s gap per host, but only inside one process. Concurrent events_bot jobs and this tracker do not coordinate.

| Host | Existing systems and rate | Tracker plan |
|---|---|---|
| www.sebi.gov.in | events_bot, 3 listings every 15 min, 1.1 s gap | Per-item page and PDF fetch at 3.0 s gap, only while no events_bot `tick` run is in progress (checked through the public Actions API before each batch) |
| rbi.org.in, www.rbi.org.in, rbidocs | events_bot 2 RSS every 15 min plus ID backfill (max 25 per poll), curl_cffi, 418 bursts | Same rule, 3.0 s gap |
| www.incometaxindia.gov.in | events_bot, 3 POSTs every 15 min | Same rule |
| www.pib.gov.in | events_bot every 15 min | Same rule |
| api.bseindia.com, www.bseindia.com | events_bot every 15 min, disclosures pipelines weekly at 0.5 s | PDF fetch at 3.0 s, outside the Friday 00:00 local run |
| www.nseindia.com, nsearchives | surveillance (1.5 s, Tue to Sat 00:00, 08:00, 14:00, report re-scrapes 08:00 to 10:30), announcements (1.5 s, Mon to Fri 09:00 to 18:30), events_bot ASM and GSM every 15 min, weekly disclosures | Phase D circulars at 20:30 daily, 2.0 s gap, one session per run. 20:30 is clear of every scheduled NSE scrape |
| www.sec.gov | sec-13f-tracker token bucket at 8 req/s, Tue to Sat 05:00 | Tier 3, 20:30 run at 1.0 s gap. The 13F rate already exceeds rule 5 (it follows SEC's own 10 req/s policy). Not ours to change. Open question 6 |
| www.federalreserve.gov, home.treasury.gov | events_bot | Not fetched here |

### 3.5 Delivery slots

| Weekday | IST | System | Channel |
|---|---|---|---|
| Mon to Fri | 07:40 on failure | momentum Kite login | email |
| Mon to Fri | 08:00 (fallbacks 08:30, 09:00) | morning brief | email |
| Mon to Sat | 08:00 (fallbacks 08:30, 09:00) | NSE announcements report | email |
| Mon to Sat | 08:00, 09:30, 10:30 | NSE deals report (surveillance) | email |
| Tue to Sat | 05:00, 05:05 | 13F and congress alerts | email |
| Tue to Sat | 07:00 | events_bot US Morning Wrap | email |
| Mon to Fri | 16:05 | live tests mail | email |
| Mon to Fri | 16:30 | momentum daily | email |
| Mon to Fri | 18:30 | events_bot Daily Macro Digest | email |
| Sat | 08:00 | Weekly Macro Review | email |
| Sat | 09:00 | events_bot Weekly Digest | email |
| Sat | 10:00 | NSE deals weekly | email |
| Fri | about 00:00 | NSE weekly update | email |
| any | on event | events_bot MPC, FOMC and data-print alerts, health alerts | email |

Decision: Monday 09:00 collides with the 09:00 fallback slots of the morning brief and the announcements report, and sits between deal-report retries. The compliance digest moves to **Monday 09:15 IST**, which no other system uses.

### 3.6 Capacity

| Item | Now | Growth |
|---|---|---|
| Postgres, nse-announcements | 2.07 GB | events_bot about 13 MB a day of gzipped blobs (about 0.4 GB a month), so about 3.3 GB by end of Feb 2027 before this tracker |
| Storage | bucket `magazines` 858 MB | n/a |
| Tracker, estimate | none yet | Tier 1 since 22 Aug 2022 is roughly 3,000 to 5,000 documents. PDFs go to bucket `compliance-docs` (about 1 to 2 GB). Extracted text in Postgres about 100 to 200 MB |
| Actions minutes | BAC-Brindco is a personal account. Billing not readable with the current token scope | Tracker estimate per month: daily 300 min, nightly notes batch on llama.cpp 600 to 900 min, weekly and monthly 100 min, digest 20 min. Total about 1,000 to 1,300 min against a 2,000 (Free) or 3,000 (Pro) private quota shared with momentum-tracker, morning-brief, raas-fx-macro, 13F, congress and telegram-magazines |

The Supabase plan tier is UNVERIFIED. events_bot blob growth is the larger risk to the shared project. Flagged to its owners, not changed.

### 3.7 Secrets

| Need | Share by name | New |
|---|---|---|
| Database | none. The Macro Review uses `RAAS_DB_DSN` as the owner DSN, events_bot uses `EVENTS_BOT_DSN` | `COMPLIANCE_DSN`, a login role that owns schema `compliance` and is a member of `compliance_reader`. Not the owner DSN. Missing from this repo today, needed before Phase B |
| SMTP | Same Gmail sender pattern as the Macro Review (`RAAS_SMTP_USER`, `RAAS_SMTP_PASSWORD`, `RAAS_SMTP_HOST`, `RAAS_SMTP_PORT`, `RAAS_MAIL_FROM`). Secrets cannot be shared across repos on a personal account, so the same values are set again under these names | none |
| Recipients | none | `COMPLIANCE_MAIL_TO`, `COMPLIANCE_OPERATOR_MAIL` (both secrets, no defaults in code) |
| Live switch | none | variable `COMPLIANCE_LIVE` |
| Model | none | variable `LLM_GGUF` (same name and default as events_bot) |
| Trigger | cron-job.org account used by the other pipelines | a fine-grained token with `actions:write` on this repo only |

## 4. Decisions

1. New private repo `BAC-Brindco/raas-compliance-tracker`, local at `Z:\Data Pipelines\raas-compliance-tracker`.
2. Ten events_bot sources are REUSED through views in a new schema `events_bot_share`. The tracker never reads `events_bot` tables directly.
3. The tracker fetches each in-scope item's own page or PDF (one request per new item, never a listing) to get the reference number and hash. Where events_bot already archived the item PDF (digested SEBI items), the tracker reads those bytes from the view instead.
4. Twenty-nine BUILD rows split across Phases B and D as the build plan orders them. Six DROP rows.
5. Compliance digest at Monday 09:15 IST.
6. Shared-host fetches wait for idle events_bot ticks and use a 3.0 s gap.
7. Vendored events_bot core pinned at `5283ce2`.
8. Pre-trade matrix rows: Macro Review assets (FX first), then the APEX-4 MCX contracts, then a small offshore seed file.

## 5. Proposals

| Proposal | Path | Blocks |
|---|---|---|
| events_bot read-only views and `compliance_reader` role | `docs/proposals/events_bot/` | B3 (the REUSE reader). Phase B adapters for BUILD sources can start without it |
| events_bot Budget extension (Finance Bill and Memorandum PDFs, Budget-day event) | described in `docs/proposals/events_bot/README.md`, patch to follow after the views are approved | A22 by 22 Jan. One-off fallback otherwise |

## 6. Open questions

1. **Approval of the events_bot views (F-07).** Who signs off for the Events Bot, and can it be applied before 14 Dec?
2. **COMPLIANCE_DSN.** Not present. It needs a login role created by the database owner, after the views migration.
3. **Supabase plan tier and the Actions minutes quota.** Needed to confirm capacity. Reading Actions billing needs `gh auth refresh -s user`.
4. **IBIT, US ETF and VDA rows.** No list exists anywhere. Who owns the list of instruments for those two blocks?
5. **Commit identity.** Rule 7 bars personal names in file metadata. Which author name and email should commits in this repo use?
6. **sec-13f-tracker at 8 req/s** exceeds rule 5. It follows SEC policy. Accept as an exception, or raise with its owner?
7. **events_bot blob growth** (about 0.4 GB a month). Raise with its owners.
8. **Plan documents.** `docs/BUILD_PLAN.docx` and `docs/SOURCE_MAP.docx` name individuals, so they are git-ignored until a version without names exists.
