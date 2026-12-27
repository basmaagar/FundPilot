# storage/ - where the ID photos live, for how long, and how the phone sends them

```
phone ──(presigned link, 10 min)──► S3 bucket (private, encrypted)  or  the app's memory (default)
                                         │
desktop app ◄── reads the 3 images ──────┘ ── copies to memory ── DELETES them right away
```

| file | role |
|---|---|
| `base.py` | `Store` interface, key rules (`sessions/<random id>/<front|back|selfie>`), image type from bytes |
| `memory.py` | the default: images in this process's memory only, expire by themselves |
| `local.py` | folder backend, Fernet-encrypted, signed upload tokens |
| `s3.py` | S3 backend (SSE-S3, presigned POST limited in size and type) |
| `vault.py` | consent gate, retention (`purge_session`, `purge_expired`), audit log without personal data |
| `handoff.py` | signed phone links, tiny HTTP server + the phone page, QR code |
| `net.py` | finds the computer's Wi-Fi address (ranks Wi-Fi above Docker/WSL/VirtualBox), firewall helpers |
| `phone_check.py` | `python -m storage.phone_check`: tells you why the phone cannot connect |
| `setup_s3.py` | one-time bucket setup: block public access, encryption, 1-day expiry, CORS |

Retention: the app deletes the images as soon as they are processed or the user withdraws consent;
`purge_expired()` removes anything older than `FUNDPILOT_RETENTION_MIN` (30 by default) at start-up; the S3
lifecycle rule (1 day) is the last net (S3 runs it about once a day, so it is not the main mechanism).

## Use the memory store (default, nothing to set up)
`streamlit run app.py` -> tick the consent box -> tab "Use my phone" -> scan the QR code (same Wi-Fi).
Windows may ask to allow Python through the firewall for private networks: allow it.

## The phone cannot connect?
Run `python -m storage.phone_check`, scan its QR code with the phone. Green tick = the network is fine. Otherwise, in this order:
1. Phone and computer on the same Wi-Fi (not mobile data, not a guest network). Without internet, use the Windows mobile hotspot.
2. Windows network type is *Private* (Public blocks incoming connections), and the port is allowed once, in an administrator PowerShell:
   `netsh advfirewall firewall add rule name="FundPilot phone" dir=in action=allow protocol=TCP localport=8765 profile=private`
3. Several addresses (Docker, WSL...)? Choose the Wi-Fi one in the app, or set `FUNDPILOT_HANDOFF_HOST=<address>` in `.env`.
4. Port 8765 taken? The app moves to the next free port by itself; `FUNDPILOT_HANDOFF_PORT` changes the first one tried.

## Use AWS S3 (new free-plan account)
1. Create the account, then: MFA on the root user, a budget alert (e.g. 5 USD), and an IAM user with this policy only
   (replace the bucket name):
   `s3:PutObject, s3:GetObject, s3:DeleteObject, s3:ListBucket` on `arn:aws:s3:::BUCKET` and `arn:aws:s3:::BUCKET/*`
   (setup_s3 also needs `s3:CreateBucket` and `s3:PutBucket*` once: use an admin profile for that one run).
2. `python -m pip install boto3` then `aws configure` (or set `AWS_ACCESS_KEY_ID` / `AWS_SECRET_ACCESS_KEY`; never commit them).
3. `python -m storage.setup_s3 --bucket fundpilot-id-<yourname> --region eu-west-3 --origin http://<your-LAN-IP>:8765`
4. Run the app with:
   ```
   $env:FUNDPILOT_STORE="s3"; $env:FUNDPILOT_S3_BUCKET="fundpilot-id-<yourname>"; $env:FUNDPILOT_S3_REGION="eu-west-3"
   streamlit run app.py
   ```
Tests without an account: `python -m pip install "moto[s3]"` then `python -m unittest storage.test_storage -v`.