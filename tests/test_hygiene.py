"""Rule 7 (no personal data or credentials in the repo) and rule 9 (house text rules) on what is committed."""
import re
import subprocess
from pathlib import Path

import yaml

from raas_compliance.house import violations

ROOT = Path(__file__).resolve().parents[1]
EMAIL = re.compile(rb"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")
# Inside compressed PDF or zip streams random bytes can look like an address. Real domains are lowercase.
EMAIL_BINARY = re.compile(rb"[A-Za-z0-9._%+\-]+@[a-z0-9\-]+(?:\.[a-z0-9\-]+)*\.[a-z]{2,}")
BINARY = (".pdf", ".zip", ".gz", ".png", ".jpg")
ALLOWED_EMAILS = {b"noreply@anthropic.com", b"redacted@example.invalid", b"BAC-Brindco@users.noreply.github.com",
                  b"someone@example.invalid"}


def tracked() -> list[Path]:
    try:
        out = subprocess.run(["git", "ls-files", "-co", "--exclude-standard"], cwd=ROOT, capture_output=True,
                             check=True).stdout.decode().splitlines()
    except (OSError, subprocess.CalledProcessError):
        return [p for p in ROOT.rglob("*") if p.is_file() and ".venv" not in p.parts and ".git" not in p.parts]
    return [ROOT / f for f in out if (ROOT / f).is_file()]


def test_no_email_addresses_in_repo():
    bad = []
    for p in tracked():
        if p.suffix in (".pyc",) or "certs" in p.parts:
            continue
        rx = EMAIL_BINARY if p.suffix.lower() in BINARY else EMAIL
        for m in rx.findall(p.read_bytes()):
            if m not in ALLOWED_EMAILS and not m.endswith((b".png", b".jpg", b".svg", b".gif")):
                bad.append(f"{p.relative_to(ROOT)}: {m[:3].decode(errors='replace')}...")
    assert not bad, bad[:10]


def test_no_secrets_in_repo():
    pat = re.compile(rb"(?:password|secret|api[_-]?key|token)\s*[:=]\s*['\"][^'\"\s$]{12,}", re.I)
    bad = [str(p.relative_to(ROOT)) for p in tracked()
           if p.suffix in (".py", ".yaml", ".yml", ".toml", ".md", ".sql") and "tests" not in p.parts
           and pat.search(p.read_bytes())]
    assert not bad, bad


def test_docs_follow_house_rules():
    bad = []
    for p in list((ROOT / "docs").rglob("*.md")) + [ROOT / "README.md"]:
        if not p.exists():
            continue
        for i, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1):
            if line.lstrip().startswith(("|", "```", "    ", "-- ", "#!")) or "`" in line:
                continue     # tables, code and SQL keep their own punctuation
            v = violations(line)
            if v:
                bad.append(f"{p.relative_to(ROOT)}:{i} {v}")
    assert not bad, bad[:15]


def test_config_text_a_person_reads_follows_house_rules():
    for name, key, fields in (("matrix_rules.yaml", "rules", ("conditions",)),
                              ("calendar.yaml", "recurring", ("title", "action")),
                              ("entities.yaml", "entities", ("label",))):
        for row in yaml.safe_load((ROOT / "config" / name).read_text(encoding="utf-8"))[key]:
            for f in fields:
                assert not violations(" ".join(str(row.get(f) or "").split())), (name, row.get("id"), f)
