"""Storage for ID images: local (encrypted) or AWS S3, behind one interface. See storage/README.md."""
import os

from .base import SLOTS, NotFound, Store, StoreError
from .local import LocalStore
from .s3 import S3Store
from .vault import ConsentError, Vault, new_session_id


def get_store(upload_base_url=""):
    """FUNDPILOT_STORE=local (default) or s3 (needs FUNDPILOT_S3_BUCKET, optional FUNDPILOT_S3_REGION)."""
    if os.environ.get("FUNDPILOT_STORE", "local").lower() == "s3":
        bucket = os.environ.get("FUNDPILOT_S3_BUCKET")
        if not bucket:
            raise StoreError("FUNDPILOT_STORE=s3 needs FUNDPILOT_S3_BUCKET")
        return S3Store(bucket, os.environ.get("FUNDPILOT_S3_REGION", "eu-west-3"))
    return LocalStore(os.environ.get("FUNDPILOT_VAULT_DIR", "data/vault"), upload_base_url)


def get_vault(upload_base_url="", max_age_s=None):
    age = max_age_s or int(os.environ.get("FUNDPILOT_RETENTION_MIN", "30")) * 60
    return Vault(get_store(upload_base_url), age)