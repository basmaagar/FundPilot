"""A plain note to the user's own address, sent through n8n (the receipt workflow carries any plain email: recipient, subject, body).

Used by the Goal page to mail the user their own route summary. The body is built by the caller from the goal and the route only:
no identity data, no ID numbers. The same shared secret, callback and event log as the other deliveries are used, so the status
(queued -> sent | failed) is followed the same way. The same note to the same address is never mailed twice."""
import hashlib
import json
import secrets
import urllib.error
import urllib.request
from datetime import datetime, timezone

from .receipt import receipt_url
from .service import ACTIVE, EMAIL_RE, DeliveryError

MAX_BODY = 20000


def send_note(delivery, recipient, subject, body, kind="note", program_ids=None):
    """Queue the note. Returns the public record (like Delivery.submit). Raises DeliveryError when it must not go."""
    recipient = (recipient or "").strip()
    if not EMAIL_RE.match(recipient):
        raise DeliveryError("That does not look like a valid email address.")
    if not (body or "").strip() or not (subject or "").strip():
        raise DeliveryError("The note is empty.")
    if len(body) > MAX_BODY:
        raise DeliveryError("The note is too long.")
    url = receipt_url(delivery)
    if not (delivery.webhook_url and url):
        raise DeliveryError("Sending email needs n8n (FUNDPILOT_N8N_WEBHOOK_URL).")
    key = hashlib.sha256(("note|" + recipient.lower() + "|" + subject + "|" + body).encode()).hexdigest()
    dup = delivery.log.find_key(key, ACTIVE)
    if dup:
        dup["duplicate"] = True
        return dup
    when = datetime.now(timezone.utc).isoformat(timespec="seconds")
    rid = "n_" + secrets.token_urlsafe(12)
    delivery.log.add(rid, "created", status="created", kind=kind, program_ids=list(program_ids or []),
                     recipient_domain=recipient.split("@")[1].lower(), idempotency_key=key, route=None, created_iso=when)
    payload = {"request_id": rid, "kind": kind, "recipient": recipient, "subject": subject, "body": body,
               "callback_url": f"{delivery.public_url}/callback"}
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
