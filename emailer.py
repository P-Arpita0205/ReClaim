"""
emailer.py - Send e-mail alerts.

If MAIL_SERVER is set in .env, e-mails are sent through SMTP.
Otherwise they are printed to the console (handy for a local demo).
"""
import smtplib
import logging
import threading
from email.message import EmailMessage

from flask import current_app

log = logging.getLogger(__name__)


def _deliver_smtp(cfg_dict, msg, to):
    try:
        with smtplib.SMTP(cfg_dict["MAIL_SERVER"], cfg_dict["MAIL_PORT"], timeout=10) as smtp:
            if cfg_dict["MAIL_USE_TLS"]:
                smtp.starttls()
            if cfg_dict["MAIL_USERNAME"]:
                smtp.login(cfg_dict["MAIL_USERNAME"], cfg_dict["MAIL_PASSWORD"])
            smtp.send_message(msg)
    except (smtplib.SMTPException, OSError) as e:
        log.error("E-mail to %s failed: %s", to, e)


def send_email(to, subject, body):
    """Send a plain-text e-mail (in background thread for SMTP so requests stay fast)."""
    cfg = current_app.config

    if not cfg.get("MAIL_SERVER"):
        print("\n" + "=" * 60)
        print(f"[EMAIL - console mode]\nTo: {to}\nSubject: {subject}\n\n{body}")
        print("=" * 60 + "\n", flush=True)
        return True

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
