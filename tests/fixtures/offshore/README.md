# Offshore fixtures (phase D)

Recorded 9 Dec 2026 through the tracker's polite client (gate, robots.txt, per-host gap; www.sec.gov at
3 s with a generic declared User-Agent; www.irs.gov with curl_cffi impersonation). Tests never touch the
network. Every email address was replaced with `redacted@example.invalid` (fincen_nr.html and
fincen_fatf6.html carried the FinCEN press address).

| file | source | changes |
|---|---|---|
| fr_850.json | Federal Register API, 31 CFR 850, newest 20 | as served |
| fr_ois.json | Federal Register API, agency investment-security-office, newest 20 | as served |
| fr_sec.json | Federal Register API, SEC RULE + PRORULE, newest 20 | as served |
| ofac_ra.html | ofac.treasury.gov/recent-actions | as served |
| ofac_ra_20261208.html | ofac.treasury.gov/recent-actions/20261208 | every SDN entry for an individual (natural person) replaced with `[individual entry removed from fixture]` |
| sdn_trim.xml | Sanctions List Service SDN.XML (29.6 MB, 19,600 entries) | trimmed to the header (Publish_Date, Record_Count) and the first 40 non-individual entries (~980 lines); the closing tag was re-added |
| sec_pr.rss | www.sec.gov/news/pressreleases.rss | enforcement items that name natural persons removed (17 of 25 items kept) |
| irs_news.html | irs.gov/newsroom/news-releases-for-current-month | as served |
| irs_irb_2026-50_highlights.html, irs_irb_2026-47_highlights.html | irs.gov/irb/2026-50_irb, 2026-47_irb | cut after the HIGHLIGHTS part (full issues are 0.2 to 0.7 MB) |
| irs_irb_2026-50_rp-2026-37.html | the Rev. Proc. 2026-37 article from irs.gov/irb/2026-50_irb | that article only, in a minimal wrapper; the drafting-information paragraph (author name and phone) replaced |
| fincen_nr.html | www.fincen.gov/news/news-releases | email redacted |
| fincen_fatf6.html | FinCEN release "Financial Action Task Force Identifies Jurisdictions ... -6" (30 Oct 2026) | email redacted |
