"""Health rules for every adapter (rule 10) plus the upstream events_bot health of the shared sources.

Rules: consecutive_errors (a source failed N runs in a row), stale (no new record for longer than the
adapter's stale_after_days), never_succeeded (enabled for a week, never a success), upstream (events_bot
reports the shared source failing). Alerts open once per condition and clear when it goes away.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from .house import esc, house_text, page
from .mailer import Message


@dataclass
class Breach:
    source: str | None
    rule: str
    detail: str


def evaluate(db, adapters) -> list[Breach]:
    now = datetime.now(timezone.utc)
    rows = {r["source"]: r for r in db.q("select * from source_health")}
    out: list[Breach] = []
    for a in adapters:
        h = rows.get(a.id)
        if h is None:
            continue
        if h["consecutive_errors"] >= a.health.max_consecutive_errors:
            out.append(Breach(a.id, "consecutive_errors",
                              f"{h['consecutive_errors']} failed runs in a row. Last error: {h['last_error']}"))
        if a.health.stale_after_days and h["last_success_at"]:
            newest = h["last_new_record_at"] or db.one(
                "select max(first_seen_at) as m from records where source = %s", (a.id,))["m"]
            if newest is not None and now - newest > timedelta(days=a.health.stale_after_days):
                out.append(Breach(a.id, "stale", f"No new record since {newest:%d %b %Y} "
                                                 f"(threshold {a.health.stale_after_days} days)"))
        if h["last_success_at"] is None and h["last_run_at"] and h["consecutive_errors"] >= 7:
            out.append(Breach(a.id, "never_succeeded", f"No successful run yet. Last error: {h['last_error']}"))
    from .reuse import upstream_health
    for u in upstream_health(db):
        if (u["consecutive_errors"] or 0) >= 3:
            out.append(Breach(f"eb_{u['source_id']}", "upstream",
                              f"events_bot reports {u['consecutive_errors']} failed polls of {u['source_id']}. "
                              f"The tracker reads this source from events_bot, so it is stale too"))
    return out


def sync(db, breaches: list[Breach]) -> list[Breach]:
    fresh = [b for b in breaches if db.raise_alert(b.source, b.rule, b.detail)]
    db.clear_alerts({(b.source or "", b.rule) for b in breaches})
    return fresh


def alert_message(b: Breach, stamp: str) -> Message:
    subj = house_text(f"[COMPLIANCE HEALTH] {b.source or 'tracker'} {b.rule}")
    detail = house_text(b.detail)
    body = f"<p><b>{esc(b.source or 'tracker')}</b> {esc(b.rule)}</p><p>{esc(detail)}</p>"
    return Message(kind="health", ref=f"{b.source}:{b.rule}:{stamp}", subject=subj,
                   html=page(subj, body), text=f"{b.source} {b.rule}\n{detail}")
