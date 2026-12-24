"""The Vault: consent + retention rules on top of any Store.

  * nothing is stored without a recorded consent for that session;
  * images are deleted by the app right after processing (purge_session);
  * purge_expired() is the safety net (call it at app start and on a timer); on S3 a lifecycle rule
    is a second net, but it only runs about once a day;
  * an audit log (JSON lines, no personal data: random session id, event, time) proves what happened.
"""
import json
import secrets
import time
from pathlib import Path

import cv2
import numpy as np

from .base import MAX_IMAGE_BYTES, SLOTS, StoreError, image_type, session_key

CONSENT_VERSION = "2026-12-23-fr"
CONSENT_TEXT = (
    "J'accepte que FundPilot traite les photos de ma carte d'identité et mon selfie pour vérifier mon identité. "
    "Les photos sont conservées uniquement le temps de la vérification, supprimées juste après (et automatiquement au bout de "
    "{minutes} minutes au plus tard). Si le texte d'un champ ne peut pas être lu de façon fiable, un petit recadrage de ce seul "
    "champ (jamais la carte entière ni ma photo de visage) peut être envoyé à Google Gemini, si cette option est activée, pour le "
    "lire. Je peux retirer mon consentement et supprimer mes données à tout moment.")
PURPOSES = ("identity_check", "gemini_crop_fallback")


class ConsentError(StoreError):
    pass


def new_session_id():
    return secrets.token_urlsafe(16)


class Vault:
    def __init__(self, store, max_age_s=1800, audit_path="data/audit.jsonl"):
        self.store, self.max_age_s = store, max_age_s
        self.audit_path = Path(audit_path)
        self._consents = {}

    # ---- audit
    def audit(self, event, session_id=None, **info):
        self.audit_path.parent.mkdir(parents=True, exist_ok=True)
        row = {"t": int(time.time()), "event": event, "session": session_id, **info}
        with self.audit_path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(row) + "\n")

    # ---- consent
    def consent_text(self):
        return CONSENT_TEXT.format(minutes=self.max_age_s // 60)

    def record_consent(self, session_id, purposes=("identity_check",)):
        session_key(session_id)
        bad = set(purposes) - set(PURPOSES)
        if bad or "identity_check" not in purposes:
            raise ConsentError("consent must include identity_check and only known purposes")
        self._consents[session_id] = {"purposes": tuple(purposes), "version": CONSENT_VERSION}
        self.audit("consent", session_id, purposes=list(purposes), version=CONSENT_VERSION)

    def has_consent(self, session_id, purpose="identity_check"):
        return purpose in self._consents.get(session_id, {}).get("purposes", ())

    def withdraw(self, session_id):
        """Withdrawing consent deletes the session's images too."""
        n = self.purge_session(session_id, reason="consent_withdrawn")
        self._consents.pop(session_id, None)
        return n

    # ---- images
    def put_image(self, session_id, slot, data):
        if not self.has_consent(session_id):
            raise ConsentError("no consent recorded for this session")
        if not data or len(data) > MAX_IMAGE_BYTES:
            raise StoreError("empty or too large")
        mime = image_type(data)
        if mime is None:
            raise StoreError("not an image")
        self.store.put(session_key(session_id, slot), data, mime)
        self.audit("stored", session_id, slot=slot, bytes=len(data))

    def has_image(self, session_id, slot):
        return self.store.exists(session_key(session_id, slot))

    def received(self, session_id):
        return [s for s in SLOTS if self.has_image(session_id, s)]

    def get_image_bytes(self, session_id, slot):
        if not self.has_consent(session_id):
            raise ConsentError("no consent recorded for this session")
        return self.store.get(session_key(session_id, slot))

    def get_image(self, session_id, slot):
        """The image as a BGR array (what OpenCV and the OCR use)."""
        img = cv2.imdecode(np.frombuffer(self.get_image_bytes(session_id, slot), np.uint8), cv2.IMREAD_COLOR)
        if img is None:
            raise StoreError("not a readable image")
        return img

    # ---- retention
    def purge_session(self, session_id, reason="processed"):
        n = self.store.delete_prefix(session_key(session_id))
        self.audit("deleted", session_id, reason=reason, objects=n)
        return n

    def purge_expired(self):
        n = self.store.purge_expired(self.max_age_s)
        if n:
            self.audit("expired", None, objects=n)
        return n