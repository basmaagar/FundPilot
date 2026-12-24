"""Confirmation email after a submission to a portal, sent through n8n (second workflow: n8n/fundpilot_receipt.workflow.json).

It is only sent once the portal's receipt was read AND matched the data that was submitted. The webhook body holds no identity
data except a MASKED CIN (AB•••456): the reference, the programme, the time, the documents (name and short fingerprint) and
whether the receipt matched. The same shared secret, callback and event log as the pack delivery are used, so the status
(queued -> sent | failed) is followed the same way. The same reference to the same address is never mailed twice."""
import hashlib
import json
import secrets
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from urllib.parse import urlsplit, urlunsplit

from .log import FINAL
from .service import ACTIVE, EMAIL_RE, DeliveryError
import os


def mask_cin(cin):
    c = "".join(ch for ch in str(cin or "") if ch.isalnum()).upper()
    return c if len(c) < 5 else c[:2] + "•••" + c[-3:]


def receipt_url(delivery):
    url = os.environ.get("FUNDPILOT_N8N_RECEIPT_URL")
    if url:
        return url
    w = (delivery.webhook_url or "").strip()
    if not w:
        return None
    u = urlsplit(w)                                   # the pack webhook's last path segment becomes the receipt workflow's path
    parts = u.path.rstrip("/").split("/")
    if len(parts) < 2:
        return None
    parts[-1] = "fundpilot-receipt"
    return urlunsplit((u.scheme, u.netloc, "/".join(parts), "", ""))


def message(programme, reference, submitted_iso, verified, documents, cin=None):
    """-> (subject, plain-text body). `documents` is a list of (file name, sha256 hex)."""
    lines = ["Hello,", "", f"FundPilot submitted your application to the portal for: {programme}.", "",
             f"Receipt reference: {reference}", f"Submitted at: {submitted_iso}"]
    if cin:
        lines.append(f"Applicant ID: {mask_cin(cin)}")
    lines.append("Receipt check: the figures on the portal's receipt match what FundPilot sent." if verified
                 else "Receipt check: the receipt did NOT fully match what FundPilot sent. Check it on the portal.")
    if documents:
        lines += ["", "Documents sent (name, fingerprint):"] + [f"- {n}  [{h[:12]}]" for n, h in documents]
    lines += ["", "Keep the reference: it is the only proof of this submission. FundPilot keeps no copy of the receipt page.",
              "This message was sent by FundPilot after your approval."]
    return f"FundPilot: application submitted ({reference})", "\n".join(lines)


def send_receipt(delivery, recipient, programme, reference, verified, documents, cin=None, program_id=None, submitted_iso=None):
    """Queue the confirmation. Returns the public record (like Delivery.submit). Raises DeliveryError when it must not go."""
    recipient = (recipient or "").strip()
    if not EMAIL_RE.match(recipient):
        raise DeliveryError("That does not look like a valid email address.")
    if not reference or not verified:
        raise DeliveryError("A confirmation is only sent for a submission whose receipt was read and matched.")
    url = receipt_url(delivery)
    if not (delivery.webhook_url and url):
        raise DeliveryError("Confirmation emails need n8n (FUNDPILOT_N8N_WEBHOOK_URL).")
    key = hashlib.sha256(("receipt|" + reference + "|" + recipient.lower()).encode()).hexdigest()
    dup = delivery.log.find_key(key, ACTIVE)
    if dup:
        dup["duplicate"] = True
        return dup
    when = submitted_iso or datetime.now(timezone.utc).isoformat(timespec="seconds")
    subject, body = message(programme, reference, when, verified, documents, cin)
    rid = "r_" + secrets.token_urlsafe(12)
    delivery.log.add(rid, "created", status="created", kind="receipt", reference=reference, program_ids=[program_id] if program_id else [],
                     recipient_domain=recipient.split("@")[1].lower(), idempotency_key=key, route=None, created_iso=when)
    payload = {"request_id": rid, "kind": "receipt", "recipient": recipient, "subject": subject, "body": body,
               "reference": reference, "callback_url": f"{delivery.public_url}/callback"}
    req = urllib.request.Request(url, data=json.dumps(payload).encode(), method="POST",
                                 headers={"Content-Type": "application/json", "X-FundPilot-Secret": delivery.secret.decode()})
    try:
        with urllib.request.urlopen(req, timeout=delivery.post_timeout) as r:
            if not 200 <= r.status < 300:
                raise DeliveryError(f"n8n answered HTTP {r.status}")
    except urllib.error.HTTPError as e:
        return delivery.log.add(rid, "failed", status="failed", detail=f"n8n answered HTTP {e.code}")
    except DeliveryError as e:
        return delivery.log.add(rid, "failed", status="failed", detail=str(e)[:200])
    except (urllib.error.URLError, OSError, TimeoutError) as e:
        return delivery.log.add(rid, "failed", status="failed", detail=f"n8n unreachable: {type(e).__name__}")
    return delivery.log.add(rid, "queued", status="queued", route="n8n")