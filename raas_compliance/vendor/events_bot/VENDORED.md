# Vendored from events_bot

Source: `BAC-Brindco/events-bot` at commit `1d08082435a18b555cad1944a69c915a5eb387ae` (9 Dec 2026).
The audit pinned `5283ce2`. events_bot moved on the same day. Between the two commits only `fetch.py` (one more host in `HOST_INTERMEDIATES`) and `certs/letsencrypt_yr1_root_yr_by_x1.pem` (new) changed among these files.
Re-vendor by copying the same files and re-applying the changes listed here. Never edit events_bot itself.

| File here | Upstream | Changes |
|---|---|---|
| fetch.py | events_bot/core/fetch.py | `Archive` and `Database` are typed as `Any`, so the module has no events_bot db dependency |
| timeutil.py | events_bot/core/timeutil.py | none |
| models.py | events_bot/core/models.py | `FetchResult` only |
| base.py | events_bot/extract/base.py | none |
| guard.py | events_bot/extract/guard.py | none |
| dedupe.py | events_bot/core/dedupe.py | `Database` typed as `Any`. The tracker uses `normalise_url` and `normalise_title` only |
| llm_client.py | events_bot/llm/client.py | cache table is `compliance.llm_cache`. A reply that is not JSON raises `LLMUnavailable` naming `finish_reason` and the first 160 characters |
| certs/*.pem | events_bot/core/certs | none |
