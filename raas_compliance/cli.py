"""Command line. Every workflow step is one command here.

    python -m raas_compliance.cli migrate
    python -m raas_compliance.cli run --tier 1            ingest Tier 1 (BUILD adapters + REUSE reader), graph, health
    python -m raas_compliance.cli backfill --source rbi_fema [--since 2022-08-22] [--max-chunks 10]
    python -m raas_compliance.cli seeds load|check
    python -m raas_compliance.cli graph | matrix | calendar | health
    python -m raas_compliance.cli provisions load|harvest|verify <id> --ref <ref> --quote "<text>"
    python -m raas_compliance.cli entities
    python -m raas_compliance.cli notes build [--limit 30] | pending | review <id> reviewed|rejected [--comment ..]
    python -m raas_compliance.cli digest [--date YYYY-MM-DD]
    python -m raas_compliance.cli reach [--out out/reach]  (B7, needs no database)
    python -m raas_compliance.cli status

Sends are dry run unless COMPLIANCE_LIVE is true (rule 8). Secrets and addresses are never printed.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from datetime import date, datetime, timezone

import structlog

from .settings import MIGRATIONS, Settings

log = structlog.get_logger()


def _db(s: Settings):
    from .db import Database
    return Database(s.require_dsn())


def _ctx(s: Settings, db, check_robots: bool = True):
    from .http import EventsBotGate, Http
    from .ingest import Ctx
    from .storage import make_store
    store = make_store(s, db)
    http = Http(store, db=db, gate=EventsBotGate(token=s.github_token), check_robots=check_robots)
    return Ctx(http=http, db=db, dry_run=not s.live)


def _llm(s: Settings, db):
    if not s.llm_base_url:
        return None
    from .vendor.events_bot.llm_client import LLM, LLMConfig
    llm = LLM(LLMConfig(base_url=s.llm_base_url, model=s.llm_model), db=db)
    return llm if llm.healthy() else None


def _summary(lines: list[str], printed: bool = False) -> None:
    if not printed:
        for ln in lines:
            print(ln)
    p = os.environ.get("GITHUB_STEP_SUMMARY")
    if p:
        with open(p, "a", encoding="utf-8") as f:
            f.write("\n".join(f"- {ln}" for ln in lines) + "\n")


def cmd_run(s: Settings, a) -> int:
    from . import graph, health, ingest, registry
    from .reuse import run_reuse
    db = _db(s)
    ctx = _ctx(s, db)
    ctx.max_details = a.max_details
    ctx.browser = a.browser
    if a.budget_minutes:
        ctx.deadline = time.monotonic() + 60 * a.budget_minutes
    ids = a.sources.split(",") if a.sources else None
    since = date.fromisoformat(a.since) if a.since else None
    lines = []

    def out(ln: str) -> None:       # printed as each source ends, so a cancelled job still shows its progress
        lines.append(ln)
        print(ln, flush=True)

    for ad in registry.enabled(tier=None if ids else a.tier, ids=ids):
        if getattr(ad, "needs_browser", False) and not a.browser and not hasattr(ad, "http_listing"):
            out(f"{ad.id}: skipped (needs the browser step)")
            continue
        if ctx.out_of_time():
            out(f"{ad.id}: skipped (time budget used, next run)")
            continue
        out(ingest.run(ctx, ad, since=since).line())
    if not ids:
        tier_sources = [k for k, v in __import__("raas_compliance.reuse", fromlist=["SHARED"]).SHARED.items()
                        if v.tier == a.tier]
        for r in run_reuse(ctx, sources=tier_sources, since=since):
            out(r.line())
    g = graph.build(db, since_id=0)
    lines.append(f"graph: {g['links_added']} links, {g['dated_links_added']} dated links, {g['status_changes']} status changes")
    lines.append(_health(s, db))
    lines.append(f"requests: {ctx.http.requests}")
    for ln in lines[-3:]:
        print(ln, flush=True)
    _summary(lines, printed=True)
    return 0


def _health(s: Settings, db) -> str:
    from . import health, registry
    from .mailer import deliver
    breaches = health.evaluate(db, list(registry.all_adapters().values()))
    fresh = health.sync(db, breaches)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d")
    for b in fresh:
        deliver(s, db, health.alert_message(b, stamp), to_operator=True)
    return f"health: {len(breaches)} open, {len(fresh)} new"


def cmd_backfill(s: Settings, a) -> int:
    from . import ingest, registry
    db = _db(s)
    ctx = _ctx(s, db)
    ctx.max_details = a.max_details
    ad = registry.all_adapters()[a.source]
    since = date.fromisoformat(a.since) if a.since else None
    chunks = list(ad.listing_urls(since, backfill=True))
    todo = [c for c in chunks if not db.chunk_done(ad.id, c[0])][: a.max_chunks]
    r = ingest.run_register(ctx, ad, since=since, backfill=True, chunks=todo)
    left = len([c for c in chunks if not db.chunk_done(ad.id, c[0])])
    _summary([r.line(), f"{ad.id}: {len(todo)} chunks this run, {left} left"])
    return 0


def cmd_seeds(s: Settings, a) -> int:
    from . import seeds
    db = _db(s)
    if a.action == "load":
        for r in seeds.load(_ctx(s, db)):
            print(f"{r.id} {r.status} {r.ref_norm or ''} {r.detail}")
    for c in seeds.check(db):
        print(f"{c['id']} {'OK' if c['ok'] else 'PROBLEM'} {c['name']} {'; '.join(c['problems'])}")
    return 0


def cmd_reach(s: Settings, a) -> int:
    """B7: can this machine reach every source? One listing request per adapter, no database."""
    from . import registry
    from .http import EventsBotGate, Http
    from .storage import FileStore
    from pathlib import Path
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    http = Http(FileStore(out / "store"), gate=EventsBotGate(token=s.github_token))
    rows = []
    only = set(a.only.split(",")) if a.only else None
    for ad in registry.all_adapters().values():
        if only and ad.id not in only:
            continue
        targets = ([(t.url, {}) for t in ad.snapshot_targets()[:1]] if ad.kind == "snapshot"
                   else [(u, kw) for _, u, kw in list(ad.listing_urls(None, False))[:1]])
        if not targets:
            rows.append({"source": ad.id, "ok": None, "detail": "backfill only"})
            continue
        url, kw = targets[0]
        if getattr(ad, "needs_browser", False):
            rows.append({"source": ad.id, "url": url, "ok": None, "detail": "browser source, checked by its own step"})
            continue
        try:
            res = http.fetch(url, source=ad.id, expect=ad.listing_expect if ad.kind != "snapshot" else "html",
                             conditional=False, **kw)
            n = len(ad.parse_listing(res.content, url)) if ad.kind == "register" else len(res.content)
            if n == 0:   # keep what the runner was served, for the artifact
                (out / f"{ad.id}.body").write_bytes(res.content[:500_000])
            rows.append({"source": ad.id, "url": url, "ok": True, "detail": f"{len(res.content)} bytes, parsed {n}"})
        except Exception as e:  # noqa: BLE001  report every failure kind
            rows.append({"source": ad.id, "url": url, "ok": False, "detail": f"{type(e).__name__}: {str(e)[:160]}"})
    (out / "reach.json").write_text(json.dumps(rows, indent=1), encoding="utf-8")
    md = ["| source | ok | detail |", "|---|---|---|"] + [f"| {r['source']} | {r['ok']} | {r['detail']} |" for r in rows]
    (out / "reach.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    _summary([f"{r['source']}: {'OK' if r['ok'] else ('n/a' if r['ok'] is None else 'FAIL')} {r['detail']}" for r in rows])
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="raas_compliance")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("migrate")
    r = sub.add_parser("run")
    r.add_argument("--tier", type=int, default=1)
    r.add_argument("--sources")
    r.add_argument("--since")
    r.add_argument("--browser", action="store_true")
    r.add_argument("--max-details", type=int, default=200)
    r.add_argument("--budget-minutes", type=float, default=0,
                   help="stop starting new detail fetches after this many minutes (0 means no limit)")
    b = sub.add_parser("backfill")
    b.add_argument("--source", required=True)
    b.add_argument("--since")
    b.add_argument("--max-chunks", type=int, default=12)
    b.add_argument("--max-details", type=int, default=150)
    sd = sub.add_parser("seeds")
    sd.add_argument("action", choices=["load", "check"])
    for c in ("graph", "matrix", "calendar", "health", "entities", "status"):
        sub.add_parser(c)
    pv = sub.add_parser("provisions")
    pv.add_argument("action", choices=["load", "harvest", "verify"])
    pv.add_argument("id", nargs="?")
    pv.add_argument("--ref")
    pv.add_argument("--quote")
    n = sub.add_parser("notes")
    n.add_argument("action", choices=["build", "pending", "review"])
    n.add_argument("id", nargs="?", type=int)
    n.add_argument("decision", nargs="?")
    n.add_argument("--comment")
    n.add_argument("--limit", type=int, default=30)
    n.add_argument("--budget-minutes", type=float, default=0, help="stop starting new records after this long")
    d = sub.add_parser("digest")
    d.add_argument("--date")
    rc = sub.add_parser("reach")
    rc.add_argument("--out", default="out/reach")
    rc.add_argument("--only", help="comma separated adapter ids")
    a = p.parse_args(argv)
    structlog.configure(logger_factory=structlog.PrintLoggerFactory(sys.stderr))
    s = Settings.from_env()

    if a.cmd == "reach":
        return cmd_reach(s, a)
    if a.cmd == "migrate":
        db = _db(s)
        print("applied:", db.migrate(MIGRATIONS) or "nothing new")
        return 0
    if a.cmd == "run":
        return cmd_run(s, a)
    if a.cmd == "backfill":
        return cmd_backfill(s, a)
    if a.cmd == "seeds":
        return cmd_seeds(s, a)
    db = _db(s)
    if a.cmd == "graph":
        from . import graph
        print(graph.build(db))
        llm = _llm(s, db)
        if llm:
            print("model link proposals (draft):", graph.propose_with_model(db, llm))
    elif a.cmd == "entities":
        from . import matrix
        print("entities:", matrix.load_entities(db), "instruments:", matrix.load_instruments(db))
    elif a.cmd == "matrix":
        from . import matrix
        matrix.load_entities(db)
        matrix.load_instruments(db)
        _summary([f"matrix: {matrix.compute(db)}"])
    elif a.cmd == "calendar":
        from . import digest
        print("calendar rows added:", digest.sync_calendar(db))
    elif a.cmd == "health":
        _summary([_health(s, db)])
    elif a.cmd == "provisions":
        from . import provisions
        if a.action == "load":
            print("config rows:", provisions.load_config(db))
        elif a.action == "harvest":
            print("citations stored:", provisions.harvest(db))
        else:
            reviewer = os.environ.get("COMPLIANCE_REVIEWER", "")
            if not reviewer:
                print("set COMPLIANCE_REVIEWER to a role label first")
                return 2
            print(provisions.verify(db, a.id, a.ref, a.quote, reviewer))
    elif a.cmd == "notes":
        from . import notes
        if a.action == "build":
            llm = _llm(s, db)
            _summary([f"notes: {notes.build(db, llm, a.limit, a.budget_minutes)}"
                      + ("" if llm else " (no local model, interpretation parts skipped)")])
        elif a.action == "pending":
            for r in notes.pending_review(db):
                print(f"[{r['id']}] {r['ref_norm']} {r['entity_id'] or ''} {r['part']}: {r['body']}")
        else:
            print(notes.review(db, a.id, a.decision, os.environ.get("COMPLIANCE_REVIEWER", ""), a.comment))
    elif a.cmd == "digest":
        from . import digest
        from .mailer import deliver
        day = date.fromisoformat(a.date) if a.date else date.today()
        digest.sync_calendar(db, day)
        msg = digest.compose(db, day)
        n_new = msg.text.splitlines()[0].split(":")[-1].strip()
        digest.save(db, msg, int(n_new or 0))
        _summary([f"digest {msg.ref}: {deliver(s, db, msg)}"])
    elif a.cmd == "status":
        for r in db.q("select source, count(*) as n, max(first_seen_at) as last from records group by source order by source"):
            print(f"{r['source']}: {r['n']} records, last {r['last']:%d %b %Y %H:%M}")
        for r in db.q("select source, consecutive_errors, last_error from source_health where consecutive_errors > 0"):
            print(f"FAILING {r['source']}: {r['consecutive_errors']} {r['last_error']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
