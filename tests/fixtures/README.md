# Fixtures

Recorded from the live sources on 9 Dec 2026 through the tracker's own polite client
(gate, robots.txt, per-host gap). Tests read these files and never the network (rule 10).

`sebi/sebi_mc_104743_p1-3.pdf` is pages 1 to 3 of the master circular PDF (126 pages, 1.7 MB),
cut with PyMuPDF to keep the repo small. Every other file is the bytes as served, except that email
addresses are replaced with redacted@example.invalid (`rbi/rbi_faq146.html`, and the CDSL PDF in
`depositories/`). To re-record, fetch through `raas_compliance.http.Http` into a scratch folder, review,
redact, then copy in. `tests/test_hygiene.py` fails if an address is left.
