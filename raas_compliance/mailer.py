"""SMTP delivery. Addresses come only from secrets (COMPLIANCE_MAIL_TO, COMPLIANCE_OPERATOR_MAIL) and are
never printed or logged (rule 7). Dry run (the default until COMPLIANCE_LIVE is true) writes the message to
out/ instead of sending it (rule 8). Every send is claimed in compliance.sends first, so a re-run never
sends twice."""
from __future__ import annotations

import re
import smtplib
import ssl
from dataclasses import dataclass
from email.message import EmailMessage
from email.utils import formatdate, make_msgid, parseaddr

import truststore

from .house import violations
from .settings import Settings


@dataclass
class Message:
    kind: str           # digest | health | run_summary
    ref: str            # idempotency key within kind
    subject: str
    html: str
    text: str


def deliver(settings: Settings, db, msg: Message, to_operator: bool = False) -> str:
    """Returns 'sent', 'dry_run', 'duplicate' or 'not_configured'. Never raises on a send failure:
    the failure is stored on the sends row and returned as 'failed: <reason>'."""
    # Composers run house_text over everything they write. Verbatim quotes are exempt (FLAGS F-14), so the
    # body is not re-checked here. The subject never carries a quote.
    bad = violations(msg.subject)
    if bad:
        raise ValueError(f"house rules broken in {msg.kind} {msg.ref}: {bad}")
    dry = not settings.live
    if db is not None and not db.claim_send(msg.kind, msg.ref, dry):
        return "duplicate"
    if dry:
        out = settings.out_dir / "outbox"
        out.mkdir(parents=True, exist_ok=True)
        safe = re.sub(r"[^A-Za-z0-9_.-]+", "_", f"{msg.kind}_{msg.ref}")[:120]
        (out / f"{safe}.html").write_text(msg.html, encoding="utf-8")
        (out / f"{safe}.txt").write_text(msg.subject + "\n\n" + msg.text, encoding="utf-8")
        return "dry_run"
    rcpt = settings.operator_mail if to_operator else settings.mail_to
    if not (settings.smtp_host and settings.smtp_from and rcpt):
        if db is not None:
            db.finish_send(msg.kind, msg.ref, "not configured")
        return "not_configured"
    m = EmailMessage()
    m["Subject"] = msg.subject
    m["From"] = settings.smtp_from
    m["To"] = settings.smtp_from          # recipients go in Bcc, so no address is shown to the others
    m["Date"] = formatdate(localtime=False)
    m["Message-ID"] = make_msgid(domain=parseaddr(settings.smtp_from)[1].split("@")[-1] or None)
    m.set_content(msg.text)
    m.add_alternative(msg.html, subtype="html")
    ctx = truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    try:
        if settings.smtp_port == 465:
            c = smtplib.SMTP_SSL(settings.smtp_host, settings.smtp_port, context=ctx, timeout=30)
        else:
            c = smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=30)
            c.starttls(context=ctx)
        with c:
            if settings.smtp_user:
                c.login(settings.smtp_user, settings.smtp_password or "")
            c.send_message(m, to_addrs=rcpt)
    except (smtplib.SMTPException, OSError) as e:
        if db is not None:
            db.finish_send(msg.kind, msg.ref, f"{type(e).__name__}")
        return f"failed: {type(e).__name__}"
    if db is not None:
        db.finish_send(msg.kind, msg.ref)
    return "sent"
