# Fixtures

Recorded from the live sources on 9 Dec 2026 through the tracker's own polite client
(gate, robots.txt, per-host gap). Tests read these files and never the network (rule 10).

`sebi/sebi_mc_104743_p1-3.pdf` is pages 1 to 3 of the master circular PDF (126 pages, 1.7 MB),
cut with PyMuPDF to keep the repo small. Every other file is the bytes as served.
Re-record with `python -m raas_compliance.cli record-fixtures` (writes to a scratch folder for review).
