"""Local backend: files under a folder, optionally encrypted at rest (Fernet = AES-128-CBC + HMAC).

The key sits in <root>/.key. That protects against someone copying the images, not against someone who
also reads the key: for real isolation use the S3 backend. Uploads from a phone arrive at the handoff
server, which calls accept_upload() with the signed token that presigned_upload() produced.
"""
import base64
import hashlib
import hmac
import json
import os
import secrets
import time
from pathlib import Path

from .base import MAX_IMAGE_BYTES, NotFound, Store, StoreError, check_key, image_type


class LocalStore(Store):
    def __init__(self, root="data/vault", upload_base_url="", encrypt=True):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.upload_base_url = upload_base_url.rstrip("/")
        self._secret = self._load("signing.key")
        self._fernet = None
        if encrypt:
            try:
                from cryptography.fernet import Fernet
                self._fernet = Fernet(base64.urlsafe_b64encode(hashlib.sha256(self._load("data.key")).digest()))
            except ImportError:
                print("storage: 'cryptography' is not installed, the local vault is NOT encrypted")

    @property
    def encrypted(self):
        return self._fernet is not None

    def _load(self, name):
        path = self.root / f".{name}"
        if not path.exists():
            path.write_bytes(secrets.token_bytes(32))
            try:
                path.chmod(0o600)
            except OSError:
                pass
        return path.read_bytes()

    def _path(self, key):
        return self.root / check_key(key)

    def put(self, key, data, content_type="application/octet-stream"):
        path = self._path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(self._fernet.encrypt(data) if self._fernet else data)
        path.with_suffix(".meta").write_text(json.dumps({"type": content_type, "at": time.time()}))

    def get(self, key):
        path = self._path(key)
        if not path.exists():
            raise NotFound(key)
        raw = path.read_bytes()
        return self._fernet.decrypt(raw) if self._fernet else raw

    def exists(self, key):
        return self._path(key).exists()

    def delete(self, key):
        path = self._path(key)
        for p in (path, path.with_suffix(".meta")):
            p.unlink(missing_ok=True)

    def list(self, prefix=""):
        base = self.root / "sessions"
        if not base.exists():
            return []
        keys = [p.relative_to(self.root).as_posix() for p in base.rglob("*") if p.is_file() and p.suffix != ".meta"]
        return sorted(k for k in keys if k.startswith(prefix))

    def delete_prefix(self, prefix):
        n = 0
        for key in self.list(prefix):
            self.delete(key)
            n += 1
        folder = self.root / prefix.rstrip("/")
        if folder.is_dir() and not any(folder.iterdir()):
            folder.rmdir()
        return n

    def purge_expired(self, max_age_s):
        n, now = 0, time.time()
        for key in self.list("sessions/"):
            if now - self._path(key).stat().st_mtime > max_age_s:
                self.delete(key)
                n += 1
        for d in (self.root / "sessions").glob("*"):
            if d.is_dir() and not any(d.iterdir()):
                d.rmdir()
        return n

    # ---- presigned-style upload (signed token, checked by the handoff server)
    def _sign(self, payload):
        body = base64.urlsafe_b64encode(json.dumps(payload, separators=(",", ":")).encode()).decode().rstrip("=")
        sig = hmac.new(self._secret, body.encode(), hashlib.sha256).hexdigest()[:32]
        return f"{body}.{sig}"

    def presigned_upload(self, key, ttl_s=600, max_bytes=MAX_IMAGE_BYTES):
        check_key(key)
        token = self._sign({"k": key, "e": int(time.time()) + ttl_s, "m": max_bytes})
        return {"method": "POST", "url": f"{self.upload_base_url}/upload/{token}", "fields": {}}

    def verify_token(self, token):
        try:
            body, sig = token.rsplit(".", 1)
            good = hmac.new(self._secret, body.encode(), hashlib.sha256).hexdigest()[:32]
            if not hmac.compare_digest(sig, good):
                raise ValueError
            payload = json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))
        except Exception:
            raise StoreError("invalid upload token") from None
        if payload["e"] < time.time():
            raise StoreError("upload link expired")
        return check_key(payload["k"]), int(payload["m"])

    def accept_upload(self, token, data):
        """Called by the handoff server with the raw body of a phone upload."""
        key, max_bytes = self.verify_token(token)
        if not data or len(data) > max_bytes:
            raise StoreError("empty or too large")
        mime = image_type(data)
        if mime is None:
            raise StoreError("not an image")
        self.put(key, data, mime)
        return key