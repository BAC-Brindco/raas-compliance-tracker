# Open decisions

The build proceeds on each default and never blocks on these.

| ID | Decision | Default | Owner |
|---|---|---|---|
| F-01 | Backfill depth | 22 Aug 2022 (OI Rules) | Head of Strategy |
| F-02 | Entity facts: exchange membership, trusts' offshore route, LLP net worth for the OPI cap | member = true, confirm per entity. Others null, which blocks the action line, not the note | AJA, Finsec |
| F-03 | Note reviewer | AJA or the Head of Compliance | Head of Strategy |
| F-04 | DIFC | No DFSA source until the vehicle is set up | Head of Strategy |
| F-05 | Pre-trade answer | Matrix view plus digest for v1 | Head of Strategy |
| F-06 | Runner-blocked sites | Fall back to PIB or a flagged secondary source, no proxy | Operator |
| F-07 | events_bot views | Owners approve `docs/proposals/events_bot/` before it is applied | Events Bot owners |
| F-08 | Digest slot | Monday 09:15 IST, because 09:00 collides with two fallback slots (OVERLAP_AUDIT 3.5) | Operator |
| F-09 | IBIT, US ETF and VDA matrix rows | No list exists anywhere. Seed `config/instruments_offshore.yaml`, confirmed by the Head of Strategy | Head of Strategy |
| F-10 | NCDEX | Dropped for v1, because no book holds NCDEX contracts | Head of Strategy |
| F-11 | Budget extension | Proposal to events_bot. If not merged by 22 Jan, a one-off Budget-day pull here | Events Bot owners |
| F-12 | sec-13f-tracker at 8 req/s on www.sec.gov | Recorded as a pre-existing exception to rule 5 | Operator |
| F-13 | Commit identity and RBI host | Generic repo-local identity "RAAS Compliance Tracker" with the GitHub noreply address, so no personal name is in the history. RBI is read from www.rbi.org.in, the host events_bot uses | Operator |
| F-14 | House rules and verbatim text | Quotes from a source are shown as printed, even with dashes or semicolons. Titles and everything the tracker or the model writes go through `house_text` | Head of Compliance |
| F-15 | Document store | The only bucket key is the project-wide service key. Default store is the database (`compliance.blobs`) until a key scoped to the `compliance-docs` bucket exists | Operator |
| F-16 | Scanned PDFs with no text layer | Stored with URL and SHA-256 and no text. No OCR, because OCR output is not verbatim. Notes and matrix rules cannot cite them. First case: the FIU-IND VDA guidelines of 8 Jan 2026 | Head of Compliance |
| F-17 | MCX and MCXCCL | Not built. Both robots.txt files disallow all crawlers except Googlebot. Options: written permission from MCX, or member notices received by the APEX desk | Head of Strategy |
| F-18 | SEBI FAQs and orders | No FAQ listing exists in SEBI's menus, so Informal Guidance (sid 2, ssid 10) is tracked instead. Orders cover AO (smid 6) and WTM (smid 2). Other order types are listed in the audit | Head of Compliance |
| F-19 | FATF | The FATF site sits behind a browser challenge. FinCEN's notices that relay each plenary are used instead, flagged as a secondary source | Head of Compliance |
| F-20 | CDSL content signals | CDSL's robots.txt allows crawling but signals limits on AI use. CDSL records are stored and shown, but their text is not given to the model. Notes for CDSL get the verbatim and citation parts only | Head of Compliance |
| F-21 | RBI robots.txt | **Decided 10 Dec 2026 by the operator.** www.rbi.org.in and rbidocs answer /robots.txt with an "Unauthorised Access" page (HTTP 418) to every client, from this machine and from a GitHub runner, while their pages load. These hosts are now treated as publishing no readable rules (`robots_unreadable: allow` in `config/hosts.yaml`). A readable robots.txt would still be obeyed, and pacing and the events_bot gate still apply. If a direct fetch fails, the tracker uses the copy events_bot archived (fallback). The direct copy comes first because it carries more (Master Directions, FAQs and drafts are not in events_bot) | Operator |
| F-25 | Sources blocked on GitHub runners | dea.gov.in refuses the connection (fallback e-Gazette, F-06). www.cdslindia.com answers 403 (no workaround attempted, CDSL stays local only or off). Both work from this machine | Operator |
| F-22 | NSE circular filter | Per-security notices (listings, suspensions, surveillance, corporate actions) are dropped. 17 of 151 circulars were kept over the 9 recorded days | Head of Compliance |
| F-23 | events_bot gate | `windows.yml` is excluded, because its burst jobs sleep for hours and would block every run | Operator |
| F-24 | RBI Reporting Master Direction id | **Closed 10 Dec 2026.** Page id 10202 carries RBI FED MD 18/2015-16, checked by `must_contain` on a live run | Operator |
