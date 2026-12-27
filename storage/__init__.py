"""Storage for ID images: this process's memory (default) or AWS S3, behind one interface. See storage/README.md."""
import os
from pathlib import Path

from .base import SLOTS, NotFound, Store, StoreError
from .local import LocalStore
from .memory import MemoryStore
from .s3 import S3Store
from .vault import ConsentError, Vault, new_session_id


def get_store(upload_base_url=""):
    """In memory (default), or FUNDPILOT_STORE=s3 (needs FUNDPILOT_S3_BUCKET, optional FUNDPILOT_S3_REGION). The app never uses the folder store."""
    if os.environ.get("FUNDPILOT_STORE", "").lower() == "s3":
        bucket = os.environ.get("FUNDPILOT_S3_BUCKET")
        if not bucket:
            raise StoreError("FUNDPILOT_STORE=s3 needs FUNDPILOT_S3_BUCKET")
        return S3Store(bucket, os.environ.get("FUNDPILOT_S3_REGION", "eu-west-3"))
    return MemoryStore(upload_base_url)


def _purge_old_folder(age):
    """Earlier versions kept encrypted photos in a folder: the expired ones are still deleted at start-up, as before."""
    root = Path(os.environ.get("FUNDPILOT_VAULT_DIR", "data/vault"))
    if (root / "sessions").is_dir():
        LocalStore(root).purge_expired(age)


def get_vault(upload_base_url="", max_age_s=None):
    age = max_age_s or int(os.environ.get("FUNDPILOT_RETENTION_MIN", "30")) * 60
    _purge_old_folder(age)
    store = get_store(upload_base_url)
    if isinstance(store, MemoryStore):
        store.max_age_s = age
    return Vault(store, age)