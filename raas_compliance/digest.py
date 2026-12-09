"""C6: weekly digest, Monday 09:15 IST (FLAGS F-08), plus the calendar it reads.

Sections: new records by issuer, status changes, changed pages (Master Directions, FAQs), comment windows
closing, filings in the next 30 days, publication events from events_bot (through the view, never copied),
notes waiting for review, matrix cells changed, open health alerts. All tracker-written text passes
house_text. Source titles are shown as printed except for dashes and semicolons. Verbatim quotes are
shown in quotation blocks unchanged (FLAGS F-14).
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

import yaml

from .house import esc, house_text, page
from .mailer import Message
from .settings import CONFIG


# ---- calendar ------------------------------------------------------------------------------------
def sync_calendar(db, today: date | None = None, horizon_days: int = 400) -> int:
    today = today or date.today()
    cfg = yaml.safe_load((CONFIG / "calendar.yaml").read_text(encoding="utf-8"))
    n = 0
    for r in cfg.get("recurring", []):
        for y in (today.year, today.year + 1):
            for md in r["dates"]:
                d = date.fromisoformat(f"{y}-{md}")
                if today - timedelta(days=7) <= d <= today + timedelta(days=horizon_days):
                    n += _cal(db, d, None, r["kind"], r["title"], None, r["entity_type"], r["action"], r["basis"], "config")
    for r in db.q("select ref_norm, title, comment_deadline, entity_type from records where comment_deadline is not null "
                  "and comment_deadline >= %s", (today - timedelta(days=7),)):
        n += _cal(db, r["comment_deadline"], None, "comment_window", house_text("Comments due: " + r["title"])[:300],
                  r["ref_norm"], r["entity_type"], "Optional. Comment if the change affects RAAS.", r["ref_norm"], "records")
    return n


def _cal(db, d, end, kind, title, ref, et, action, basis, source) -> int:
    row = db.one("insert into calendar (event_date, window_end, kind, title, ref_norm, entity_type, action, basis, source) "
                 "values (%s,%s,%s,%s,%s,%s,%s,%s,%s) on conflict (kind, title, event_date) do nothing returning id",
                 (d, end, kind, house_text(title), ref, et or [], house_text(action or ""), basis, source))
    return int(row is not None)


def upstream_events(db, start: date, end: date) -> list[dict]:
    from .reuse import views_applied
    if not views_applied(db):
        return []
    return db.q("select title, scheduled_at, source_id from events_bot_share.events "
                "where scheduled_at::date between %s and %s order by scheduled_at", (start, end))


# ---- digest ------------------------------------------------------------------------------------------
def week_start(today: date) -> date:
    return today - timedelta(days=today.weekday())


def _t(s: str | None) -> str:
    return esc(house_text(s or ""))


def compose(db, today: date | None = None) -> Message:
    today = today or date.today()
    ws = week_start(today)
    since = datetime.combine(ws - timedelta(days=7), datetime.min.time(), tzinfo=timezone.utc)
    parts: list[str] = []
    txt: list[str] = []

    new = db.q("select source, ref_norm, title, url, issue_date, tier, (meta->>'issuer') as issuer from records "
               "where first_seen_at >= %s order by tier, issuer, issue_date desc nulls last", (since,))
    parts.append(f"<h2>New records ({len(new)})</h2>")
    txt.append(f"New records: {len(new)}")
    if new:
        rows = "".join(f"<tr><td>{r['tier']}</td><td>{_t(r['issuer'] or r['source'])}</td><td>{_t(r['ref_norm'] if not r['ref_norm'].startswith('NOREF') else 'no number')}</td>"
                       f"<td><a href=\"{esc(r['url'])}\">{_t(r['title'])}</a></td><td>{r['issue_date'] or ''}</td></tr>"
                       for r in new[:150])
        parts.append("<table><tr><th>Tier</th><th>Issuer</th><th>Ref</th><th>Title</th><th>Issued</th></tr>"
                     f"{rows}</table>")
        if len(new) > 150:
            parts.append(f"<p>{len(new) - 150} more in the register.</p>")

    changed = db.q("select l.to_ref, l.relation, l.from_ref, l.evidence_quote, l.evidence_page from effective_links l "
                   "where l.created_at >= %s and l.relation in ('supersedes','withdraws','consolidates','amends') "
                   "order by l.created_at", (since,))
    parts.append(f"<h2>Superseded, withdrawn or amended ({len(changed)})</h2>")
    txt.append(f"Status changes: {len(changed)}")
    for c in changed[:60]:
        parts.append(f"<p>{_t(c['to_ref'])} {_t(c['relation'].replace('supersedes', 'superseded by').replace('withdraws', 'withdrawn by').replace('consolidates', 'consolidated into').replace('amends', 'amended by'))} {_t(c['from_ref'])}"
                     f" <span class=\"tag\">page {c['evidence_page']}</span></p><blockquote>{esc(c['evidence_quote'])}</blockquote>")

    snaps = db.q("select s.source, s.url, s.updated_as_on, s.diff from snapshots s where s.changed and s.fetched_at >= %s "
                 "order by s.fetched_at", (since,))
    parts.append(f"<h2>Pages that changed without a new circular ({len(snaps)})</h2>")
    txt.append(f"Changed pages: {len(snaps)}")
    for s in snaps:
        upd = f" Updated as on {s['updated_as_on']:%d %b %Y}." if s["updated_as_on"] else ""
        added = [ln[1:] for ln in (s["diff"] or "").splitlines() if ln.startswith("+") and not ln.startswith("+++")][:6]
        parts.append(f"<p><a href=\"{esc(s['url'])}\">{_t(s['source'])}</a>.{_t(upd)}</p>"
                     + "".join(f"<blockquote>{esc(a)}</blockquote>" for a in added))

    cal = db.q("select event_date, kind, title, action, confirmed, ref_norm from calendar where event_date between %s and %s "
               "order by event_date", (today, today + timedelta(days=30)))
    ev = upstream_events(db, today, today + timedelta(days=30))
    parts.append(f"<h2>Next 30 days ({len(cal) + len(ev)})</h2>")
    txt.append(f"Next 30 days: {len(cal) + len(ev)}")
    for c in cal:
        flag = "" if c["confirmed"] else " <span class=\"tag\">deadline not yet confirmed</span>"
        parts.append(f"<p>{c['event_date']:%d %b %Y}: {_t(c['title'])}. {_t(c['action'])}{flag}</p>")
    for e in ev:
        parts.append(f"<p>{e['scheduled_at']:%d %b %Y}: {_t(e['title'])} <span class=\"tag\">from events_bot</span></p>")

    pend = db.one("select count(*) as n from notes where is_interpretation and status = 'draft'")["n"]
    mat = db.one("select count(*) filter (where status = 'draft') as draft, count(*) filter (where computed_at >= %s) as changed, "
                 "count(*) as total from matrix", (since,))
    parts.append("<h2>Review queue</h2>")
    parts.append(f"<p>{pend} interpretation notes waiting for review. Pre-trade matrix: {mat['total']} cells, "
                 f"{mat['draft']} draft, {mat['changed']} changed this week.</p>")
    txt.append(f"Notes waiting for review: {pend}. Matrix cells changed: {mat['changed']}")

    alerts = db.q("select source, rule, detail from health_alerts where cleared_at is null order by raised_at")
    parts.append(f"<h2>Source health ({len(alerts)} open)</h2>")
    for a in alerts:
        parts.append(f"<p>{_t(a['source'])} {_t(a['rule'])}: {_t(a['detail'])}</p>")
    txt.append(f"Open health alerts: {len(alerts)}")

    subject = house_text(f"RAAS compliance digest, week of {ws:%d %b %Y}")
    intro = ("<p class=\"tag\">Quoted blocks are the source text as printed. Everything else is written by the "
             "tracker. Interpretation is marked as such and stays draft until reviewed.</p>")
    html = page(subject, f"<h1>{esc(subject)}</h1>{intro}" + "".join(parts))
    return Message(kind="digest", ref=ws.isoformat(), subject=subject, html=html, text="\n".join(txt))


def save(db, msg: Message, count: int) -> None:
    db.q("insert into digests (week_start, subject, html, text, record_count) values (%s,%s,%s,%s,%s) "
         "on conflict (week_start) do update set html = excluded.html, text = excluded.text, "
         "record_count = excluded.record_count, created_at = now()",
         (date.fromisoformat(msg.ref), msg.subject, msg.html, msg.text, count))
