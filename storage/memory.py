"""The app's default store: images stay in the memory of this process, never on disk, and expire by themselves."""
import secrets
import threading
import time

from .base import NotFound, check_key
from .local import LocalStore


class MemoryStore(LocalStore):
    """Same interface and signed uploads as the folder store, without any file."""

    encrypted = False

    def __init__(self, upload_base_url="", max_age_s=1800):
        self.upload_base_url, self.max_age_s = upload_base_url.rstrip("/"), max_age_s
        self._secret, self._items, self._lock = secrets.token_bytes(32), {}, threading.RLock()

    def put(self, key, data, content_type="application/octet-stream"):
        with self._lock:
            self.purge_expired(self.max_age_s)
            self._items[check_key(key)] = (time.time(), bytes(data))

    def get(self, key):
        with self._lock:
            self.purge_expired(self.max_age_s)
            if check_key(key) not in self._items:
                raise NotFound(key)
            return self._items[key][1]

    def exists(self, key):
        with self._lock:
            self.purge_expired(self.max_age_s)
            return check_key(key) in self._items

    def delete(self, key):
        with self._lock:
            self._items.pop(check_key(key), None)

    def list(self, prefix=""):
        with self._lock:
            return sorted(k for k in self._items if k.startswith(prefix))

    def delete_prefix(self, prefix):
        with self._lock:
            keys = self.list(prefix)
            for k in keys:
                del self._items[k]
            return len(keys)

    def purge_expired(self, max_age_s):
        with self._lock:
            old = [k for k, (at, _) in self._items.items() if time.time() - at > max_age_s]
            for k in old:
                del self._items[k]
            return len(old)
