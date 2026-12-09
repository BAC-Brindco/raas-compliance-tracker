# browser/ fixtures (MCA, e-Gazette)

Recorded 9 Dec 2026 through the tracker's own polite client (`raas_compliance.http.Http`: robots.txt,
per-host gap, curl_cffi Chrome impersonation for www.mca.gov.in only). No browser was needed to record them.
Tests read these files and never the network or a browser (rule 10). No email addresses were present
(checked; none replaced) and no personal names are in the kept content.

- `mca_search_2026.json`: GET https://www.mca.gov.in/bin/ebook/dms/searchDoc?...&searchKeyword=2026&length=100
  (sent with Referer = the e-book page and X-Requested-With: XMLHttpRequest). Bytes as served.
- `mca_gsr968_p1.pdf`: page 1 of 8 of G.S.R. 968(E) dated 3 Nov 2026 (gazette CG-DL-E-04112026-277682), from
  /bin/ebook/dms/getdocument?doc=NzA2NjMyNDE3&docCategory=Notifications&type=open. Trimmed with PyMuPDF:
  only page 1 kept, embedded images removed, fonts subset (text layer unchanged). The later pages, which
  carry the signatory's name, are not included.
- `egazette_finance_2026-11_p1.html`: SearchMinistry.aspx result page 1 of 4 (Ministry of Finance,
  November 2026, 51 gazettes), reached by the postback chain Default -> SearchMenu -> btnMinistry ->
  ddlMinistry=18 -> ImgSubmitDetails. The `__VIEWSTATE` and `__EVENTVALIDATION` values were replaced by
  `TRIMMED` (about 67 KB of opaque session state); everything else as served.
