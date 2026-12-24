"""One-time setup of the private S3 bucket (run it with your IAM user's credentials):

    python -m storage.setup_s3 --bucket fundpilot-id-yourname-eu --region eu-west-3 [--origin http://192.168.1.20:8765]

It creates the bucket in the chosen region (if missing) and then: blocks ALL public access, enables default
encryption (SSE-S3), adds a lifecycle rule that expires everything under sessions/ after 1 day (a safety
net only, the app deletes images right after processing) and a CORS rule so a phone page can POST
a presigned upload. Run with --check to only print what is configured.
"""
import argparse
import json


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--bucket", required=True)
    ap.add_argument("--region", default="eu-west-3", help="eu-west-3 = Paris, eu-south-2 = Spain, eu-west-1 = Ireland")
    ap.add_argument("--origin", action="append", default=[], help="origin of the phone page (repeatable); default any")
    ap.add_argument("--expire-days", type=int, default=1)
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args()
    import boto3
    s3 = boto3.client("s3", region_name=a.region)
    if not a.check:
        try:
            s3.head_bucket(Bucket=a.bucket)
        except Exception:
            s3.create_bucket(Bucket=a.bucket, CreateBucketConfiguration={"LocationConstraint": a.region})
            print("bucket created")
        s3.put_public_access_block(Bucket=a.bucket, PublicAccessBlockConfiguration={
            "BlockPublicAcls": True, "IgnorePublicAcls": True, "BlockPublicPolicy": True, "RestrictPublicBuckets": True})
        s3.put_bucket_encryption(Bucket=a.bucket, ServerSideEncryptionConfiguration={"Rules": [
            {"ApplyServerSideEncryptionByDefault": {"SSEAlgorithm": "AES256"}}]})
        s3.put_bucket_lifecycle_configuration(Bucket=a.bucket, LifecycleConfiguration={"Rules": [{
            "ID": "expire-id-images", "Status": "Enabled", "Filter": {"Prefix": "sessions/"},
            "Expiration": {"Days": a.expire_days}, "AbortIncompleteMultipartUpload": {"DaysAfterInitiation": 1}}]})
        s3.put_bucket_cors(Bucket=a.bucket, CORSConfiguration={"CORSRules": [{
            "AllowedMethods": ["POST"], "AllowedOrigins": a.origin or ["*"], "AllowedHeaders": ["*"], "MaxAgeSeconds": 300}]})
    report = {}
    for name, call in (("public_access_block", lambda: s3.get_public_access_block(Bucket=a.bucket)["PublicAccessBlockConfiguration"]),
                       ("encryption", lambda: s3.get_bucket_encryption(Bucket=a.bucket)["ServerSideEncryptionConfiguration"]["Rules"]),
                       ("lifecycle", lambda: s3.get_bucket_lifecycle_configuration(Bucket=a.bucket)["Rules"]),
                       ("cors", lambda: s3.get_bucket_cors(Bucket=a.bucket)["CORSRules"])):
        try:
            report[name] = call()
        except Exception as e:
            report[name] = f"NOT CONFIGURED ({type(e).__name__})"
    print(json.dumps(report, indent=2, default=str))


if __name__ == "__main__":
    main()