"""
emailer.py - Send e-mail alerts (Brevo HTTPS API, SMTP, or console fallback).

Priority:
  1. BREVO_API_KEY (HTTPS port 443) — works on Render Free Tier where SMTP ports are blocked.
  2. MAIL_SERVER (SMTP) — works locally with Gmail App Password or on paid hosts.
  3. Console print — handy for local demos without mail credentials.
"""
import json
import logging
import smtplib
import threading
import urllib.error
import urllib.request
from email.message import EmailMessage
from email.utils import parseaddr

from flask import current_app

log = logging.getLogger(__name__)


def _deliver_brevo(api_key, sender, to, subject, body):
    sender_name, sender_email = parseaddr(sender)
    if not sender_email:
        sender_email = sender.strip()
    payload = {
        "sender": {"name": sender_name or "ReClaim", "email": sender_email},
        "to": [{"email": to}],
        "subject": subject,
        "textContent": body,
    }
    req = urllib.request.Request(
        "https://api.brevo.com/v3/smtp/email",
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "accept": "application/json",
            "api-key": api_key,
            "content-type": "application/json",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=12) as resp:
            print(f"[ReClaim Email] Sent via Brevo to {to} (HTTP {resp.status}).", flush=True)
    except urllib.error.HTTPError as e:
        err_body = e.read().decode("utf-8", errors="ignore")[:200]
        print(f"[ReClaim Email] Brevo failed for {to}: HTTP {e.code} {err_body}", flush=True)
        log.error("Brevo e-mail to %s failed: HTTP %s %s", to, e.code, err_body)
    except Exception as e:
        print(f"[ReClaim Email] Brevo failed for {to}: {e}", flush=True)
        log.error("Brevo e-mail to %s failed: %s", to, e)


def _deliver_smtp(cfg_dict, msg, to):
    try:
        with smtplib.SMTP(cfg_dict["MAIL_SERVER"], cfg_dict["MAIL_PORT"], timeout=10) as smtp:
            if cfg_dict["MAIL_USE_TLS"]:
                smtp.starttls()
            if cfg_dict["MAIL_USERNAME"]:
                smtp.login(cfg_dict["MAIL_USERNAME"], cfg_dict["MAIL_PASSWORD"])
            smtp.send_message(msg)
        print(f"[ReClaim Email] Sent via SMTP to {to}.", flush=True)
    except (smtplib.SMTPException, OSError) as e:
        print(f"[ReClaim Email] SMTP failed for {to}: {e}", flush=True)
        log.error("E-mail to %s failed: %s", to, e)


def send_email(to, subject, body):
    """Send a plain-text e-mail (in background thread so requests stay fast)."""
    cfg = current_app.config

    # 1) Brevo HTTPS API (works on Render Free Tier)
    brevo_key = cfg.get("BREVO_API_KEY", "").strip()
    if brevo_key:
        sender = cfg.get("MAIL_SENDER") or cfg.get("MAIL_USERNAME") or "ReClaim <no-reply@college.edu.in>"
        if cfg.get("TESTING"):
            _deliver_brevo(brevo_key, sender, to, subject, body)
        else:
            threading.Thread(
                target=_deliver_brevo, args=(brevo_key, sender, to, subject, body), daemon=True
            ).start()
        return True

    # 2) Console fallback when no mail provider is configured
    if not cfg.get("MAIL_SERVER"):
        print("\n" + "=" * 60)
        print(f"[EMAIL - console mode]\nTo: {to}\nSubject: {subject}\n\n{body}")
        print("=" * 60 + "\n", flush=True)
        return True

    # 3) Standard SMTP (localhost / paid hosts)
    msg = EmailMessage()
    msg["From"] = cfg["MAIL_SENDER"]
    msg["To"] = to
    msg["Subject"] = subject
    msg.set_content(body)

    cfg_copy = {
        "MAIL_SERVER": cfg["MAIL_SERVER"],
        "MAIL_PORT": cfg["MAIL_PORT"],
        "MAIL_USE_TLS": cfg["MAIL_USE_TLS"],
        "MAIL_USERNAME": cfg["MAIL_USERNAME"],
        "MAIL_PASSWORD": cfg["MAIL_PASSWORD"],
    }
    if cfg.get("TESTING"):
        _deliver_smtp(cfg_copy, msg, to)
    else:
        threading.Thread(target=_deliver_smtp, args=(cfg_copy, msg, to), daemon=True).start()
    return True
