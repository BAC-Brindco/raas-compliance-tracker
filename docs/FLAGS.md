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
