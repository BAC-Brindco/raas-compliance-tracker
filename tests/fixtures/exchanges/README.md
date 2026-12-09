# Exchange fixtures

Recorded from the live sources on 9 Dec 2026 through the tracker's own polite client (`Http`, events_bot
gate, robots.txt, per-host gap). Tests read these files and never the network (rule 10).

Every email address was replaced with `redacted@example.invalid` before saving (two in each India INX page,
none in the NSE and NSE IX JSON). In the PDFs, email addresses in text, mailto links and the objects that
held them were removed, a signatory's name and phone number were redacted, and document metadata (author
names) was cleared.

| File | Source | Changes |
|---|---|---|
| `nse_circulars.json` | `www.nseindia.com/api/circulars?fromDate=01-12-2026&toDate=09-12-2026` | as served |
| `nse_circulars_2022_first40.json` | same API, 22-08-2022 to 21-09-2022 | trimmed to the first 40 of 517 rows |
| `nse_master_table.html` | `www.nseindia.com/static/resources/consolidated-master-circulars` | only the master-circular `<table>` kept (page was 335 KB) |
| `nse_CMPT77842_p1.pdf` | `nsearchives.nseindia.com/content/circulars/CMPT77842.pdf` | page 1 of 2, metadata cleared |
| `nseix_circulars.json` | `www.nseix.com/api/circulars?fromdate=01-11-2026&todate=09-12-2026` | as served |
| `nseix_circulars_2022.json` | same API, 22-08-2022 to 21-11-2022 | as served |
| `nseix_TRADE_2892_p1.pdf` | `www.nseix.com/api/content/circulars/NSEIFSC_TRADE_2892.pdf` | page 1 of 2, mailto link removed, metadata cleared |
| `nseix_REG_2891_trimmed.zip` | `www.nseix.com/api/content/circulars/NSEIFSC_REG_2891.zip` | rebuilt: each member PDF cut to page 1, signatory redacted, Annexure.pdf stored first so the test proves name matching |
| `inx_circulars.html` | `www.indiainx.com/markets/Circulars.aspx` (GET) | emails redacted |
| `inx_period_2022-08-22_2022-09-30.html` | same page, ASP.NET postback rbPeriod 22/08/2022 to 30/09/2022 | emails redacted |
| `inx_20261207-1_p1.pdf` | `www.indiainx.com/circulars/20261207-1/20261207-1.pdf` | page 1 of 2, metadata cleared |

PDFs were cut with PyMuPDF (`select`, `subset_fonts`, `garbage=4`).
