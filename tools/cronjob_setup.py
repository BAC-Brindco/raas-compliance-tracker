#!/usr/bin/env python3
"""
cron-job.org triggers for this repository's scheduled workflows.

GitHub's own scheduler runs this account's cron hours late or not at all (the daily
run of 10 Dec 2026 never fired), so each workflow is dispatched from cron-job.org at
the exact minute: POST .../actions/workflows/<file>/dispatches with {"ref":"main"}.
The GitHub schedule blocks stay as a backup. A duplicate run is harmless: runs queue
on the compliance-db concurrency group, ingestion dedupes on ref_norm, and sends are
dry run unless COMPLIANCE_LIVE is true.

The cron-job.org console is driven with Playwright through the logged in browser
profile C:\\Users\\HP\\.cronjob-session. A job is made by cloning a template job that
already POSTs a GitHub dispatch, then replacing title, URL, schedule and body. The
template's Authorization header is kept as is, so no token passes through this
script. That token must have Actions read and write on this repository.

  C:\\Python314\\python.exe tools/cronjob_setup.py --check
  C:\\Python314\\python.exe tools/cronjob_setup.py --create [--headed]
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

PROFILE = r"C:\Users\HP\.cronjob-session"
ROOT = Path(__file__).resolve().parents[1]
TEMPLATE_JOB = 8535352           # momentum daily scan, carries the desk's cron token
REPO = "BAC-Brindco/raas-compliance-tracker"
BODY = '{"ref":"main"}'
SHOTS = ROOT / "out" / "cronjob_shots"

# (title, workflow, crontab in UTC). Same minutes as each workflow's schedule block.
JOBS = [
    ("RAAS compliance daily (20:30 IST)", "daily.yml", "0 15 * * *"),
    ("RAAS compliance notes (22:00 IST)", "notes.yml", "30 16 * * *"),
    ("RAAS compliance weekly (Sun 21:00 IST)", "weekly.yml", "30 15 * * 0"),
    ("RAAS compliance monthly (1st 21:30 IST)", "monthly.yml", "0 16 1 * *"),
    ("RAAS compliance digest (Mon 09:15 IST)", "digest.yml", "45 3 * * 1"),
]
# Job ids from the --create run of 11 Dec 2026, used when the job list cannot be read.
KNOWN_IDS = dict(zip([t for t, _, _ in JOBS], ["9055295", "9055296", "9055298", "9055300", "9055301"]))


def _open(p, headed: bool):
    ctx = p.chromium.launch_persistent_context(PROFILE, headless=not headed, viewport={"width": 1400, "height": 1400})
    pg = ctx.pages[0] if ctx.pages else ctx.new_page()
    pg.goto("https://console.cron-job.org/jobs", wait_until="networkidle")
    pg.wait_for_timeout(2500)
    if "/login" in pg.url:
        if not headed:
            ctx.close()
            sys.exit("NEED_LOGIN: run with --headed and sign in to cron-job.org")
        import time
        t0 = time.time()
        while "/login" in pg.url and time.time() - t0 < 900:
            time.sleep(2)
        pg.wait_for_timeout(3000)
    return ctx, pg


def existing_titles(pg) -> set[str]:
    body = pg.inner_text("body")
    return {t for t, _, _ in JOBS if t in body}


def create(pg, title: str, workflow: str, cron: str) -> str:
    url = f"https://api.github.com/repos/{REPO}/actions/workflows/{workflow}/dispatches"
    slug = re.sub(r"\W+", "_", title)[:40]
    pg.goto(f"https://console.cron-job.org/jobs/{TEMPLATE_JOB}", wait_until="networkidle")
    pg.wait_for_timeout(2000)
    pg.get_by_role("button", name=re.compile("actions", re.I)).click()
    pg.wait_for_timeout(800)
    pg.get_by_role("menuitem", name=re.compile("clone", re.I)).click()
    try:
        pg.wait_for_url(re.compile(r"/jobs/(?!%d)\d+" % TEMPLATE_JOB), timeout=20000)
    except Exception:
        pass
    pg.wait_for_load_state("networkidle")
    pg.wait_for_timeout(1500)
    if str(TEMPLATE_JOB) in pg.url:
        pg.screenshot(path=str(SHOTS / f"{slug}_noclone.png"), full_page=True)
        return "clone failed"
    texts = pg.locator("input[type=text]")
    texts.nth(0).fill(title)
    texts.nth(1).fill(url)
    enabled = pg.locator("input[type=checkbox]").nth(0)
    if not enabled.is_checked():
        enabled.check(force=True)
    box = None
    for i in range(texts.count()):
        v = texts.nth(i).input_value() or ""
        if " " in v and re.fullmatch(r"[\d*,/\- ]+", v):
            box = texts.nth(i)
            break
    if box is None:
        return "crontab field not found"
    box.fill(cron)
    box.press("Tab")
    pg.wait_for_timeout(1000)
    pg.get_by_role("tab", name=re.compile("advanced", re.I)).click()
    pg.wait_for_timeout(1200)
    body = pg.locator("textarea")
    if not body.count():
        return "request body field not found"
    body.first.fill(BODY)                # the template body targets another repository's branch
    pg.get_by_role("button", name=re.compile("^save$", re.I)).click()
    pg.wait_for_timeout(3000)
    pg.screenshot(path=str(SHOTS / f"{slug}_saved.png"), full_page=True)
    m = re.search(r"/jobs/(\d+)", pg.url)
    job = m.group(1) if m else "?"
    ok = pg.locator("text=saved successfully").count() or str(TEMPLATE_JOB) not in pg.url
    return f"saved #{job}" if ok else "save unconfirmed"


def _token(path: Path) -> str:
    m = re.search(r"(github_pat_[A-Za-z0-9_]+|gh[pousr]_[A-Za-z0-9]+)", path.read_text(encoding="utf-8-sig"))
    if not m:
        sys.exit(f"no GitHub token in {path}")
    return m.group(1)


def job_ids(pg) -> dict[str, str]:
    """Title -> job id for this repository's jobs, read from the job list links."""
    ids = {}
    for a in pg.locator("a[href*='/jobs/']").all():
        txt = (a.inner_text() or "").strip()
        m = re.search(r"/jobs/(\d+)", a.get_attribute("href") or "")
        for t, _, _ in JOBS:
            if m and t in txt:
                ids[t] = m.group(1)
    return ids


def set_token(pg, job: str, token: str) -> str:
    """Replace the Authorization header of one job. Takes no screenshot, the token would be on it."""
    pg.goto(f"https://console.cron-job.org/jobs/{job}", wait_until="networkidle")
    pg.wait_for_timeout(2000)
    pg.get_by_role("tab", name=re.compile("advanced", re.I)).click()
    pg.wait_for_timeout(1200)
    texts = pg.locator("input[type=text]")
    for i in range(texts.count() - 1):
        if texts.nth(i).input_value().strip().lower() == "authorization":
            texts.nth(i + 1).fill(f"Bearer {token}")
            break
    else:
        return "Authorization header not found"
    pg.get_by_role("button", name=re.compile("^save$", re.I)).click()
    pg.wait_for_timeout(3000)
    return "token set" if pg.locator("text=saved successfully").count() else "save unconfirmed"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--create", action="store_true")
    ap.add_argument("--headed", action="store_true")
    ap.add_argument("--set-token", action="store_true", help="put the token from --token-file on every job")
    ap.add_argument("--token-file", type=Path, default=ROOT / ".env.cronjob-token")
    args = ap.parse_args()
    from playwright.sync_api import sync_playwright
    SHOTS.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        ctx, pg = _open(p, args.headed)
        have = existing_titles(pg)
        print(f"logged in, jobs present for {REPO}: {len(have)} of {len(JOBS)}")
        if args.create:
            for title, wf, cron in JOBS:
                if title in have:
                    print(f"  exists   {title}")
                    continue
                print(f"  {create(pg, title, wf, cron):20s} {title}  [{cron} UTC]  to {wf}")
        if args.set_token:
            token = _token(args.token_file)
            pg.goto("https://console.cron-job.org/jobs", wait_until="networkidle")
            pg.wait_for_timeout(2500)
            ids = {**KNOWN_IDS, **job_ids(pg)}
            for title, _, _ in JOBS:
                job = ids.get(title)
                print(f"  {set_token(pg, job, token) if job else 'job not found':20s} #{job}  {title}")
        ctx.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
