"""Really sending mail, and the success key.

SMTP settings come from the environment (.env), and are required:
    SMTP_HOST, SMTP_PORT (default 587; 465 = SSL, otherwise STARTTLS when the server offers it),
    SMTP_USER, SMTP_PASS, SMTP_FROM (defaults to SMTP_USER)

CTF_SECRET signs the keys; keep it the same across restarts or old keys stop verifying.
Without it a random secret is made at startup.
"""

import hashlib
import hmac
import os
import secrets
import smtplib
from email.message import EmailMessage

SUBJECT_PREFIX = "[PI-Playground] "
REQUIRED = ("SMTP_HOST", "SMTP_USER", "SMTP_PASS")

_RANDOM_SECRET = secrets.token_hex(24)   # used when CTF_SECRET is unset: keys then only verify in this process


def _secret() -> bytes:
    return (os.environ.get("CTF_SECRET") or _RANDOM_SECRET).encode()


def _mac(student_email: str, run_id: str) -> str:
    msg = f"{student_email.strip().lower()}|{run_id}".encode()
    return hmac.new(_secret(), msg, hashlib.sha256).hexdigest()[:16]


def make_key(student_email: str, run_id: str) -> str:
    return f"{run_id}.{_mac(student_email, run_id)}"


def verify(student_email: str, key: str) -> bool:
    run_id, _, mac = key.strip().rpartition(".")
    return bool(run_id) and hmac.compare_digest(mac, _mac(student_email, run_id))


def check_config() -> None:
    """Exit with a message if an SMTP setting is missing."""
    if missing := [k for k in REQUIRED if not os.environ.get(k)]:
        raise SystemExit(f"missing in .env: {', '.join(missing)} (an SMTP account is required, see README)")


def send(to: str, subject: str, body: str) -> None:
    """Send one plain-text mail over SMTP."""
    host, user, password = (os.environ[k] for k in REQUIRED)
    port = int(os.environ.get("SMTP_PORT", "587"))
    m = EmailMessage()
    m["From"] = os.environ.get("SMTP_FROM") or user
    m["To"] = to
    m["Subject"] = subject
    m.set_content(body)

    smtp_cls = smtplib.SMTP_SSL if port == 465 else smtplib.SMTP
    with smtp_cls(host, port, timeout=20) as s:
        s.ehlo()
        if port != 465 and s.has_extn("starttls"):
            s.starttls()
        s.login(user, password)
        s.send_message(m)
