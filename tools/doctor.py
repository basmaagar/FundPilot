"""FundPilot doctor: checks AWS S3 and n8n and says what to fix. It prints no secrets.

    python -m tools.doctor            # checks everything
    python -m tools.doctor aws        # only AWS
    python -m tools.doctor n8n        # only n8n

Reads the same environment variables as the app (and a .env file in this folder, if present).
It writes a few bytes of dummy text to the bucket (under doctor/) and deletes them again.
"""
import json
import os
import re
import shutil
import subprocess
import sys
import urllib.error
import urllib.request

OK, BAD, WARN = "[ OK ]", "[FAIL]", "[WARN]"
problems = []


def say(tag, msg, hint=None):
    print(f"{tag} {msg}")
    if hint:
        print(f"       -> {hint}")
    if tag == BAD:
        problems.append(msg)


def load_env():
    p = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env")
    if not os.path.exists(p):
        return
    for line in open(p, encoding="utf-8", errors="replace"):
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


def run(cmd, timeout=25):
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, shell=(os.name == "nt"))
        return r.returncode, (r.stdout + r.stderr).strip()
    except Exception as e:
        return 1, f"{type(e).__name__}: {e}"


# ---------------------------------------------------------------- AWS
def check_aws():
    print("\n=== AWS S3 ===")
    store = os.environ.get("FUNDPILOT_STORE", "memory")
    bucket = os.environ.get("FUNDPILOT_S3_BUCKET")
    region = os.environ.get("FUNDPILOT_S3_REGION", "eu-west-3")
    say(OK if store.lower() == "s3" else WARN, f"FUNDPILOT_STORE = {store!r}",
        None if store.lower() == "s3" else "set FUNDPILOT_STORE=s3 in .env to use S3 (the default keeps the images in memory)")
    if not bucket:
        say(BAD, "FUNDPILOT_S3_BUCKET is not set", "put FUNDPILOT_S3_BUCKET=<your bucket name> in .env")
    else:
        say(OK, f"bucket name = {bucket}, region = {region}")
    try:
        import boto3
        from botocore.config import Config
    except ImportError:
        say(BAD, "boto3 is not installed", "pip install boto3")
        return
    say(OK, f"boto3 {boto3.__version__}")
    try:
        sts = boto3.client("sts", region_name=region)
        who = sts.get_caller_identity()
        say(OK, f"credentials work (account {who['Account']}, {who['Arn'].split(':')[-1]})")
    except Exception as e:
        name = type(e).__name__
        hint = {"NoCredentialsError": "no keys found. Run: aws configure   (or set AWS_ACCESS_KEY_ID / AWS_SECRET_ACCESS_KEY in .env)",
                "ClientError": "keys were rejected: re-create the access key in IAM, or the clock is wrong (check Windows date/time)",
                "EndpointConnectionError": "no connection to AWS: internet, proxy or firewall",
                "ConnectTimeoutError": "no connection to AWS: internet, proxy or firewall"}.get(name, "see the message above")
        say(BAD, f"cannot authenticate: {name}: {str(e)[:200]}", hint)
        return
    if not bucket:
        return
    s3 = boto3.client("s3", region_name=region, config=Config(signature_version="s3v4", connect_timeout=8, read_timeout=15,
                                                              retries={"max_attempts": 2}))
    try:
        s3.head_bucket(Bucket=bucket)
        say(OK, "bucket exists and you can reach it")
    except Exception as e:
        code = getattr(e, "response", {}).get("Error", {}).get("Code", type(e).__name__)
        hint = {"404": "bucket does not exist: python -m storage.setup_s3 --bucket NAME --region " + region,
                "NoSuchBucket": "bucket does not exist: python -m storage.setup_s3 --bucket NAME --region " + region,
                "403": "bucket exists but this IAM user may not use it (name taken by someone else, or missing permissions)",
                "301": "the bucket is in a different region than FUNDPILOT_S3_REGION",
                "400": "wrong region in FUNDPILOT_S3_REGION"}.get(str(code), "see the message")
        say(BAD, f"head_bucket failed: {code}", hint)
        return
    key = "doctor/test.txt"
    steps = (("put", lambda: s3.put_object(Bucket=bucket, Key=key, Body=b"fundpilot doctor", ServerSideEncryption="AES256")),
             ("get", lambda: s3.get_object(Bucket=bucket, Key=key)["Body"].read()),
             ("presign", lambda: s3.generate_presigned_url("get_object", Params={"Bucket": bucket, "Key": key}, ExpiresIn=60)),
             ("delete", lambda: s3.delete_object(Bucket=bucket, Key=key)))
    for name, fn in steps:
        try:
            out = fn()
            if name == "presign":
                try:
                    body = urllib.request.urlopen(out, timeout=15).read()
                    say(OK if body == b"fundpilot doctor" else BAD, "pre-signed link downloads the object" if body == b"fundpilot doctor" else "pre-signed link returned other data")
                except Exception as e:
                    say(BAD, f"pre-signed link not usable: {type(e).__name__}", "if the object was already deleted this is normal; otherwise check the region")
            else:
                say(OK, f"{name} object")
        except Exception as e:
            code = getattr(e, "response", {}).get("Error", {}).get("Code", type(e).__name__)
            say(BAD, f"{name} failed: {code}", "the IAM user needs s3:PutObject, GetObject, DeleteObject, ListBucket on this bucket" if code == "AccessDenied" else None)
    try:
        pab = s3.get_public_access_block(Bucket=bucket)["PublicAccessBlockConfiguration"]
        say(OK if all(pab.values()) else BAD, "public access is blocked" if all(pab.values()) else f"public access is NOT fully blocked: {pab}",
            None if all(pab.values()) else "python -m storage.setup_s3 --bucket NAME --region " + region)
    except Exception:
        say(WARN, "could not read the public-access block", "run: python -m storage.setup_s3 --bucket NAME --region " + region + " --check")
    try:
        rules = s3.get_bucket_lifecycle_configuration(Bucket=bucket)["Rules"]
        say(OK, f"lifecycle rule(s): {', '.join(r.get('ID', '?') for r in rules)}")
    except Exception:
        say(WARN, "no lifecycle rule (no automatic expiry)", "run storage.setup_s3 without --check to add it")


# ---------------------------------------------------------------- n8n
def check_n8n():
    print("\n=== n8n ===")
    code, out = run(["node", "--version"])
    ver = None
    if code == 0:
        m = re.match(r"v?(\d+)\.(\d+)", out)
        ver = int(m.group(1)) if m else None
        say(OK if ver and ver >= 24 else WARN if ver and ver >= 20 else BAD, f"node {out}",
            None if ver and ver >= 24 else "current n8n needs Node 24 or newer: install the LTS from nodejs.org, then reopen the terminal")
    else:
        say(BAD, "node is not installed or not in PATH", "install Node.js from nodejs.org, then reopen the terminal")
    code, out = run(["npm", "--version"])
    say(OK if code == 0 else BAD, f"npm {out}" if code == 0 else "npm not found")
    docker = shutil.which("docker")
    say(OK if docker else WARN, "docker found" if docker else "docker not installed",
        None if docker else "optional: docker is an alternative way to run n8n")
    url = os.environ.get("FUNDPILOT_N8N_WEBHOOK_URL")
    secret = os.environ.get("FUNDPILOT_N8N_SECRET")
    say(OK if url else BAD, "FUNDPILOT_N8N_WEBHOOK_URL is set" if url else "FUNDPILOT_N8N_WEBHOOK_URL is not set",
        None if url else "copy the Production URL of the Webhook node into .env")
    say(OK if secret and len(secret) >= 16 else BAD, "FUNDPILOT_N8N_SECRET is set" if secret else "FUNDPILOT_N8N_SECRET is not set",
        None if secret and len(secret) >= 16 else "use a long random string, the same one as in the n8n nodes")
    base = "http://localhost:5678"
    try:
        r = urllib.request.urlopen(base + "/healthz", timeout=5)
        say(OK, f"n8n answers on {base} (HTTP {r.status})")
    except Exception as e:
        say(BAD, f"n8n does not answer on {base}: {type(e).__name__}",
            "start it in another terminal: npx n8n   (first start takes minutes). If it fails, send me the error text.")
        return
    if url:
        body = json.dumps({"doctor": True}).encode()
        for label, hdr in (("without the secret", {}), ("with the secret", {"X-FundPilot-Secret": secret or ""})):
            req = urllib.request.Request(url, data=body, method="POST", headers={"Content-Type": "application/json", **hdr})
            try:
                r = urllib.request.urlopen(req, timeout=10)
                say(WARN if label.startswith("without") else OK, f"webhook {label}: HTTP {r.status}",
                    "the webhook accepted a call without the secret: check the 'Secret ok?' node" if label.startswith("without") else None)
            except urllib.error.HTTPError as e:
                good = (e.code == 401) if label.startswith("without") else (e.code < 500)
                say(OK if good else BAD, f"webhook {label}: HTTP {e.code}",
                    {404: "workflow not active or wrong URL: publish the workflow and use the Production URL (not Test URL)",
                     401: None}.get(e.code) if not good or e.code == 404 else None)
            except Exception as e:
                say(BAD, f"webhook {label}: {type(e).__name__}", "wrong URL or n8n stopped")
    port = os.environ.get("FUNDPILOT_DELIVERY_PORT", "8766")
    try:
        urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=3)
        say(OK, f"FundPilot delivery server answers on port {port}")
    except urllib.error.HTTPError:
        say(OK, f"FundPilot delivery server answers on port {port}")
    except Exception:
        say(WARN, f"FundPilot delivery server not running on port {port}", "it starts with the app; run this check while Streamlit is running")


if __name__ == "__main__":
    load_env()
    what = (sys.argv[1] if len(sys.argv) > 1 else "all").lower()
    print("FundPilot doctor, python", sys.version.split()[0], "on", sys.platform)
    if what in ("all", "aws"):
        check_aws()
    if what in ("all", "n8n"):
        check_n8n()
    print("\n" + ("Everything checked is fine." if not problems else f"{len(problems)} problem(s) found. Send me this whole output."))