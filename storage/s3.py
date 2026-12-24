"""AWS S3 backend (boto3). The bucket must be private: run `python -m storage.setup_s3` once.

Credentials come from the usual AWS places (environment, ~/.aws/credentials or an SSO profile),
never from the repository. Objects are encrypted at rest with SSE-S3 (AES-256).
"""
import time

from .base import MAX_IMAGE_BYTES, NotFound, Store, StoreError, check_key


class S3Store(Store):
    def __init__(self, bucket, region="eu-west-3", client=None, prefix=""):
        if client is None:
            try:
                import boto3
                from botocore.config import Config
            except ImportError as e:
                raise StoreError("boto3 is not installed: python -m pip install boto3") from e
            client = boto3.client("s3", region_name=region, config=Config(signature_version="s3v4"))
        self.s3, self.bucket, self.prefix = client, bucket, prefix

    def _k(self, key):
        return self.prefix + check_key(key)

    def _err(self, e, key):
        code = getattr(e, "response", {}).get("Error", {}).get("Code", "")
        if code in ("404", "NoSuchKey", "NotFound"):
            raise NotFound(key) from None
        raise StoreError(f"S3 error {code or type(e).__name__}") from None

    def put(self, key, data, content_type="application/octet-stream"):
        try:
            self.s3.put_object(Bucket=self.bucket, Key=self._k(key), Body=data, ContentType=content_type,
                               ServerSideEncryption="AES256")
        except Exception as e:
            self._err(e, key)

    def get(self, key):
        try:
            return self.s3.get_object(Bucket=self.bucket, Key=self._k(key))["Body"].read()
        except Exception as e:
            self._err(e, key)

    def exists(self, key):
        try:
            self.s3.head_object(Bucket=self.bucket, Key=self._k(key))
            return True
        except Exception as e:
            try:
                self._err(e, key)
            except NotFound:
                return False

    def delete(self, key):
        try:
            self.s3.delete_object(Bucket=self.bucket, Key=self._k(key))
        except Exception as e:
            self._err(e, key)

    def _objects(self, prefix):
        token = None
        while True:
            kw = {"Bucket": self.bucket, "Prefix": self.prefix + prefix}
            if token:
                kw["ContinuationToken"] = token
            out = self.s3.list_objects_v2(**kw)
            yield from out.get("Contents", [])
            token = out.get("NextContinuationToken")
            if not token:
                return

    def list(self, prefix=""):
        return sorted(o["Key"][len(self.prefix):] for o in self._objects(prefix))

    def delete_prefix(self, prefix):
        keys = [{"Key": o["Key"]} for o in self._objects(prefix)]
        for i in range(0, len(keys), 1000):
            self.s3.delete_objects(Bucket=self.bucket, Delete={"Objects": keys[i:i + 1000], "Quiet": True})
        return len(keys)

    def purge_expired(self, max_age_s):
        """Delete objects older than max_age_s (the lifecycle rule does this too, but only about daily)."""
        old = [{"Key": o["Key"]} for o in self._objects("sessions/")
               if time.time() - o["LastModified"].timestamp() > max_age_s]
        for i in range(0, len(old), 1000):
            self.s3.delete_objects(Bucket=self.bucket, Delete={"Objects": old[i:i + 1000], "Quiet": True})
        return len(old)

    def presigned_upload(self, key, ttl_s=600, max_bytes=MAX_IMAGE_BYTES):
        """A presigned POST: the phone uploads straight to S3; size and type are enforced by S3 itself."""
        check_key(key)
        post = self.s3.generate_presigned_post(
            Bucket=self.bucket, Key=self._k(key), ExpiresIn=ttl_s,
            Fields={"Content-Type": "image/jpeg"},
            Conditions=[["content-length-range", 1, max_bytes], ["eq", "$Content-Type", "image/jpeg"]])
        return {"method": "POST", "url": post["url"], "fields": post["fields"]}