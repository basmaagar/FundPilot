"""Storage interface for the identity images and the rules every backend follows.

Keys look like  sessions/<session_id>/<slot>  (slot = front, back or selfie). A session id is random
(secrets.token_urlsafe), so keys carry no personal data. Nothing here knows about the card contents.
"""
import re
from abc import ABC, abstractmethod

SESSION_RE = re.compile(r"^[A-Za-z0-9_-]{16,64}$")
SLOTS = ("front", "back", "selfie")
IMAGE_TYPES = ("image/jpeg", "image/png", "image/webp")
MAX_IMAGE_BYTES = 8 * 1024 * 1024


class StoreError(Exception):
    pass


class NotFound(StoreError):
    pass


def session_key(session_id, slot=None):
    if not SESSION_RE.match(session_id or ""):
        raise StoreError("invalid session id")
    if slot is None:
        return f"sessions/{session_id}/"
    if slot not in SLOTS:
        raise StoreError(f"unknown slot {slot!r}")
    return f"sessions/{session_id}/{slot}"


def check_key(key):
    if not re.fullmatch(r"sessions/[A-Za-z0-9_-]{16,64}/(front|back|selfie)", key or ""):
        raise StoreError(f"invalid key {key!r}")
    return key


def image_type(data):
    """MIME type from the first bytes (the client's Content-Type is never trusted), or None."""
    if data[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None


class Store(ABC):
    """put / get / exists / delete / list / purge_expired + presigned_upload."""

    @abstractmethod
    def put(self, key, data, content_type="application/octet-stream"): ...

    @abstractmethod
    def get(self, key): ...

    @abstractmethod
    def exists(self, key): ...

    @abstractmethod
    def delete(self, key): ...

    @abstractmethod
    def delete_prefix(self, prefix): ...

    @abstractmethod
    def list(self, prefix=""): ...

    @abstractmethod
    def purge_expired(self, max_age_s): ...

    @abstractmethod
    def presigned_upload(self, key, ttl_s=600, max_bytes=MAX_IMAGE_BYTES):
        """{'method': 'POST', 'url': ..., 'fields': {...}}: what a browser needs to upload ONE object."""