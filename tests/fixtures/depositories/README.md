# Depository and AMFI fixtures

Recorded on 9 Dec 2026 through the tracker's own polite client (`Http`: robots.txt, per-host gap,
EventsBotGate; plain client, no impersonation was needed). Tests read these files and never the network.

Every email address in every file was replaced with `redacted@example.invalid`. Signatory names were
removed from the PDFs (PyMuPDF redaction), as were signature widgets, annotations and document metadata.

| File | Source | Trimmed |
|---|---|---|
| `nsdl_dp_latest.json` | `nsdl.com/web/api/v1/circular/typewise/pdflist?type=participant-circular-dp&limit=50&page=0` | as served |
| `nsdl_dp_policy_2026.json` | same, `&limit=100&page=0&search=Policy&year=2026` | first 40 of 100 rows kept, re-serialised |
| `nsdl_master.json` | same, `type=master-circular&limit=10&page=0` | as served |
| `nsdl_speede_2026_0010.pdf` | circular NSDL/SPEED-e/POLICY/2026/0010 | 1 page (whole document), name redacted, fonts subset |
| `cdsl_communique.html` | `www.cdslindia.com/eservices/Publications/Communique` | only the communique table: first 80 of 12,741 rows plus DP2022-541/542, DP2022/427, DP202-658, DP2026/20 and DP34; page chrome removed |
| `cdsl_dp2026_843_p1.pdf` | `.../DownloadFile?eventID=DP2026-843&method=communique` | page 1 of 4, name redacted |
| `amfi_circulars.html` | `www.amfiindia.com/circulars` | only the Next.js flight `<script>` tags (the data the parser reads); markup removed |
| `amfi_cu173_p1.pdf` | `www.amfiindia.com/uploads/CU_173_AMFI_135_BP_123_2025_26_2ede6e541a.pdf` | page 1 of 3 (a scan, no text layer) |
