"""Delivery of an approved application pack through n8n (webhook), with a plain-SMTP fallback.

Flow
    FundPilot (after the user's explicit approval)  --POST webhook-->  n8n  (fetches the ZIP by a signed, short-lived link,
    sends the email, notifies, logs)  --POST callback-->  FundPilot  (status: sent | failed | retry)

Guarantees
  * nothing is sent without `approved=True` and a verified identity in the packs (the graph asks the user first);
  * the webhook body carries NO identity data: only the recipient, a subject, a hash and a download link;
  * the ZIP (it can hold supporting documents) stays in memory, never on disk, and is deleted as soon as n8n reports a final status, or when its link expires;
  * the same packs to the same recipient are never sent twice (idempotency key);
  * the SMTP fallback runs only when n8n could not be reached, so nothing was sent twice;
  * the event log keeps no personal data (recipient domain only).
"""
import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import time
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import quote

from . import smtp as smtp_mod
from .log import FINAL, RequestLog
from .package import build_zip, now_iso

EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)+$")
ACTIVE = {"queued", "retry", "sent", "sent_smtp"}


class DeliveryError(Exception):
    pass


def _b64(b):
    return base64.urlsafe_b64encode(b).decode().rstrip("=")


def _unb64(s):
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


class _Package:
    """A pack waiting for n8n. The few methods of a Path that the service needs, on bytes in memory."""

    def __init__(self, held, rid):
        self.held, self.rid = held, rid

    def exists(self):
        return self.rid in self.held

    def read_bytes(self):
        return self.held[self.rid]

    def write_bytes(self, data):
        self.held[self.rid] = data

    def unlink(self):
        self.held.pop(self.rid, None)


class Delivery:
    def __init__(self, webhook_url=None, secret=None, public_url="http://127.0.0.1:8766", out_dir="data/delivery",
                 smtp=None, link_ttl_s=900, stale_s=1800, post_timeout=10, fallback_smtp=True):
        self.webhook_url = webhook_url or None
        self.secret = (secret or "").encode()
        self.public_url = public_url.rstrip("/")
        self.out_dir = Path(out_dir)
        self.out_dir.mkdir(parents=True, exist_ok=True)
        self.log = RequestLog(self.out_dir / "requests.jsonl")
        self.smtp = smtp if (smtp and smtp.ok) else None
        self.link_ttl_s, self.stale_s, self.post_timeout = link_ttl_s, stale_s, post_timeout
        self.fallback_smtp = fallback_smtp
        if self.webhook_url and not self.secret:
            raise DeliveryError("FUNDPILOT_N8N_SECRET is required when a webhook URL is set.")
        self._packs = {}                 # request_id -> ZIP bytes, in memory only
        self._recipients = {}            # request_id -> full address, in memory only (needed for the SMTP fallback)

    # ------------------------------------------------------------------ configuration
    @property
    def enabled(self):
        return bool(self.webhook_url or self.smtp)

    def describe(self):
        route = []
        if self.webhook_url:
            route.append("n8n")
        if self.smtp and (self.fallback_smtp or not self.webhook_url):
            route.append("SMTP" + (" (fallback)" if self.webhook_url else ""))
        return " + ".join(route) or "not configured"

    # ------------------------------------------------------------------ signed links and secrets
    def _key(self, purpose):
        return hmac.new(self.secret or b"no-secret", purpose.encode(), hashlib.sha256).digest()

    def download_token(self, request_id, expires):
        payload = f"{request_id}.{int(expires)}".encode()
        return _b64(payload) + "." + _b64(hmac.new(self._key("download"), payload, hashlib.sha256).digest())

    def _check_token(self, request_id, token):
        try:
            p, sig = token.split(".", 1)
            payload = _unb64(p)
            good = hmac.new(self._key("download"), payload, hashlib.sha256).digest()
            rid, exp = payload.decode().rsplit(".", 1)
            return hmac.compare_digest(_unb64(sig), good) and rid == request_id and time.time() < int(exp)
        except Exception:
            return False

    def secret_ok(self, given):
        return bool(self.secret) and hmac.compare_digest(self.secret, (given or "").encode())

    # ------------------------------------------------------------------ submit
    def submit(self, thread, packs, program_ids, recipient, approved=False, dossiers=None):
        """Queue one delivery. Returns the public record (no personal data). Raises DeliveryError when it must not go."""
        if not approved:
            raise DeliveryError("The user has not approved this delivery.")
        if not self.enabled:
            raise DeliveryError("Delivery is not configured (set FUNDPILOT_N8N_WEBHOOK_URL or the SMTP variables).")
        recipient = (recipient or "").strip()
        if not EMAIL_RE.match(recipient):
            raise DeliveryError("That does not look like a valid email address.")
        ids = [p for p in program_ids if p in packs]
        if not ids:
            raise DeliveryError("There is no prepared pack to send.")
        if not all(packs[p].get("identity_verified") for p in ids):
            raise DeliveryError("The identity is not verified: a pack cannot be sent.")
        data, filename, digest = build_zip(packs, ids, dossiers)
        key = hashlib.sha256("|".join([thread, ",".join(sorted(ids)), recipient.lower(), digest]).encode()).hexdigest()
        dup = self.log.find_key(key, ACTIVE)
        if dup:
            dup["duplicate"] = True
            return dup
        rid = "d_" + secrets.token_urlsafe(12)
        self._file(rid).write_bytes(data)
        names = [packs[p]["name"] for p in ids]
        subject = "FundPilot application pack: " + ", ".join(names)
        body = ("Hello,\n\nPlease find attached the application pack prepared with FundPilot for: " + ", ".join(names) +
                ".\nIt is a preparation file, not an official application. Check every figure with the operator.\n"
                "It contains personal data: do not forward it.\n")
        self._recipients[rid] = recipient
        self.log.add(rid, "created", status="created", program_ids=ids, recipient_domain=recipient.split("@")[1].lower(),
                     sha256=digest, size=len(data), idempotency_key=key, route=None, created_iso=now_iso())
        if self.webhook_url:
            expires = time.time() + self.link_ttl_s
            payload = {"request_id": rid, "recipient": recipient, "subject": subject, "body": body, "filename": filename,
                       "sha256": digest, "size": len(data), "programs": names, "program_ids": ids,
                       "download_url": f"{self.public_url}/package/{quote(rid)}?t={quote(self.download_token(rid, expires))}",
                       "callback_url": f"{self.public_url}/callback", "expires_at": int(expires)}
            try:
                self._post(payload)
                return self.log.add(rid, "queued", status="queued", route="n8n")
            except DeliveryError as e:
                self.log.add(rid, "n8n_unreachable", status="created", detail=str(e)[:200])
                if not (self.smtp and self.fallback_smtp):
                    self._drop(rid)
                    return self.log.add(rid, "failed", status="failed", detail=f"n8n unreachable: {e}"[:200])
        return self._send_smtp(rid, recipient, subject, body, filename, data)

    def _post(self, payload):
        req = urllib.request.Request(self.webhook_url, data=json.dumps(payload).encode(), method="POST",
                                     headers={"Content-Type": "application/json", "X-FundPilot-Secret": self.secret.decode()})
        try:
            with urllib.request.urlopen(req, timeout=self.post_timeout) as r:
                if not 200 <= r.status < 300:
                    raise DeliveryError(f"n8n answered HTTP {r.status}")
        except urllib.error.HTTPError as e:
            raise DeliveryError(f"n8n answered HTTP {e.code}")
        except (urllib.error.URLError, OSError, TimeoutError) as e:
            raise DeliveryError(type(e).__name__)

    def _send_smtp(self, rid, recipient, subject, body, filename, data):
        try:
            smtp_mod.send(self.smtp, recipient, subject, body, filename, data)
        except Exception as e:                                     # SMTP raises many kinds of errors
            self._drop(rid)
            return self.log.add(rid, "failed", status="failed", route="smtp", detail=f"SMTP error: {type(e).__name__}")
        self._drop(rid)
        return self.log.add(rid, "sent_smtp", status="sent_smtp", route="smtp")

    # ------------------------------------------------------------------ what n8n calls
    def package_bytes(self, request_id, token):
        """The ZIP for n8n, only with a valid, unexpired token and while the request is not final."""
        rec = self.log.get(request_id)
        if not rec or rec.get("status") in FINAL or not self._check_token(request_id, token):
            return None
        pack = self._file(request_id)
        return pack.read_bytes() if pack.exists() else None

    def handle_callback(self, payload):
        """n8n reports the outcome. -> (http status, public record or error text)."""
        rid, status = str(payload.get("request_id", "")), payload.get("status")
        rec = self.log.get(rid)
        if not rec:
            return 404, "unknown request"
        if status not in ("sent", "failed", "retry"):
            return 400, "status must be sent, failed or retry"
        if rec.get("status") in FINAL:
            return 409, f"already {rec['status']}"
        detail = str(payload.get("detail", ""))[:200]
        rec = self.log.add(rid, "callback", status=status, detail=detail)
        if status in FINAL:
            self._drop(rid)
        return 200, rec

    # ------------------------------------------------------------------ status and housekeeping
    def status(self, request_id):
        self.purge_expired()
        rec = self.log.get(request_id)
        if not rec:
            return None
        return {k: rec.get(k) for k in ("request_id", "status", "route", "program_ids", "recipient_domain", "detail", "created_iso")}

    def _file(self, rid):
        return _Package(self._packs, rid)

    def _drop(self, rid):
        self._recipients.pop(rid, None)
        self._file(rid).unlink()

    def purge_expired(self):
        """Delete packages whose link expired; a request that n8n never answered becomes 'unknown'."""
        now, n = time.time(), 0
        for rec in self.log.all():
            rid, st = rec["request_id"], rec.get("status")
            last = rec["history"][-1]["at"] if rec.get("history") else now
            if st in ("queued", "retry") and now - last > self.stale_s:
                self.log.add(rid, "stale", status="unknown", detail="n8n did not report back: check the n8n executions")
                self._drop(rid)
                n += 1
            elif st == "created" and now - last > self.link_ttl_s:
                self.log.add(rid, "expired", status="expired")
                self._drop(rid)
                n += 1
        for f in self.out_dir.glob("d_*.zip"):                      # files left by earlier versions, which wrote the ZIP here
            if now - f.stat().st_mtime > self.link_ttl_s + self.stale_s:
                f.unlink()
        return n


def from_env():
    """Delivery configured from the environment (see n8n/README.md). Returns a Delivery that may be disabled."""
    from rag.gemini import load_dotenv                       # the same .env as the Gemini key (never overrides real variables)
    load_dotenv()
    cfg = smtp_mod.SMTPConfig(os.environ.get("FUNDPILOT_SMTP_HOST"), os.environ.get("FUNDPILOT_SMTP_PORT", 587),
                              os.environ.get("FUNDPILOT_SMTP_USER"), os.environ.get("FUNDPILOT_SMTP_PASSWORD"),
                              os.environ.get("FUNDPILOT_SMTP_FROM"))
    port = os.environ.get("FUNDPILOT_DELIVERY_PORT", "8766")
    return Delivery(webhook_url=os.environ.get("FUNDPILOT_N8N_WEBHOOK_URL"), secret=os.environ.get("FUNDPILOT_N8N_SECRET"),
                    public_url=os.environ.get("FUNDPILOT_DELIVERY_PUBLIC_URL", f"http://127.0.0.1:{port}"),
                    out_dir=os.environ.get("FUNDPILOT_DELIVERY_DIR", "data/delivery"), smtp=cfg,
                    fallback_smtp=os.environ.get("FUNDPILOT_DELIVERY_FALLBACK", "smtp") == "smtp")