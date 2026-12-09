"""Runtime settings. Secrets and addresses come only from the environment or this repo's .env (rule 7)."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / "config"
MIGRATIONS = ROOT / "migrations"

USER_AGENT = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/140.0.0.0 Safari/537.36")


def load_dotenv(path: Path = ROOT / ".env") -> None:
    """KEY=VALUE lines, # comments, optional quotes. A variable already in the environment wins."""
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = (x.strip() for x in line.split("=", 1))
        if len(v) >= 2 and v[0] == v[-1] and v[0] in "'\"":
            v = v[1:-1]
        os.environ.setdefault(k, v)


def _csv(v: str | None) -> list[str]:
    return [x.strip() for x in (v or "").split(",") if x.strip()]


def _bool(v: str | None) -> bool:
    return (v or "").strip().lower() in ("1", "true", "yes")


@dataclass
class Settings:
    dsn: str | None = None
    live: bool = False
    storage: str = "file"                       # file | db | bucket
    storage_dir: Path = ROOT / "archive"
    supabase_url: str | None = None
    storage_key: str | None = None
    bucket: str = "compliance-docs"
    smtp_host: str | None = None
    smtp_port: int = 587
    smtp_user: str | None = None
    smtp_password: str | None = None
    smtp_from: str | None = None
    mail_to: list[str] = field(default_factory=list)
    operator_mail: list[str] = field(default_factory=list)
    llm_base_url: str | None = None
    llm_model: str = "local"
    github_token: str | None = None
    out_dir: Path = ROOT / "out"

    @classmethod
    def from_env(cls, dotenv: bool = True) -> "Settings":
        if dotenv:
            load_dotenv()
        e = os.environ
        return cls(
            dsn=e.get("COMPLIANCE_DSN") or None,
            live=_bool(e.get("COMPLIANCE_LIVE")),
            storage=e.get("COMPLIANCE_STORAGE") or "file",
            storage_dir=Path(e["COMPLIANCE_STORAGE_DIR"]) if e.get("COMPLIANCE_STORAGE_DIR") else ROOT / "archive",
            supabase_url=(e.get("SUPABASE_URL") or "").rstrip("/") or None,
            storage_key=e.get("COMPLIANCE_STORAGE_KEY") or None,
            smtp_host=e.get("RAAS_SMTP_HOST") or None,
            smtp_port=int(e.get("RAAS_SMTP_PORT") or 587),
            smtp_user=e.get("RAAS_SMTP_USER") or None,
            smtp_password=e.get("RAAS_SMTP_PASSWORD") or None,
            smtp_from=e.get("RAAS_SMTP_FROM") or None,
            mail_to=_csv(e.get("COMPLIANCE_MAIL_TO")),
            operator_mail=_csv(e.get("COMPLIANCE_OPERATOR_MAIL")),
            llm_base_url=(e.get("LLM_BASE_URL") or "").rstrip("/") or None,
            llm_model=e.get("LLM_MODEL") or "local",
            github_token=e.get("GITHUB_TOKEN") or e.get("GH_TOKEN") or None,
        )

    def require_dsn(self) -> str:
        if not self.dsn:
            raise SystemExit("COMPLIANCE_DSN is not set. Add it to .env or the repo secrets. "
                             "It is never copied from another repo.")
        return self.dsn
