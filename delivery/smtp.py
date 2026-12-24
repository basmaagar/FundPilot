"""Fallback sender used only when n8n cannot be reached: plain SMTP (for Gmail use an app password)."""
import smtplib
import ssl
from email.message import EmailMessage


class SMTPConfig:
    def __init__(self, host, port=587, user=None, password=None, sender=None):
        self.host, self.port, self.user, self.password = host, int(port), user, password
        self.sender = sender or user

    @property
    def ok(self):
        return bool(self.host and self.sender)


def send(cfg: SMTPConfig, to, subject, body, filename, data, timeout=20):
    msg = EmailMessage()
    msg["From"], msg["To"], msg["Subject"] = cfg.sender, to, subject
    msg.set_content(body)
    msg.add_attachment(data, maintype="application", subtype="zip", filename=filename)
    ctx = ssl.create_default_context()
    if cfg.port == 465:
        with smtplib.SMTP_SSL(cfg.host, cfg.port, context=ctx, timeout=timeout) as s:
            if cfg.user:
                s.login(cfg.user, cfg.password or "")
            s.send_message(msg)
    else:
        with smtplib.SMTP(cfg.host, cfg.port, timeout=timeout) as s:
            s.ehlo()
            if s.has_extn("starttls"):
                s.starttls(context=ctx)
                s.ehlo()
            if cfg.user:
                s.login(cfg.user, cfg.password or "")
            s.send_message(msg)