# Sending an application pack with n8n

FundPilot prepares the pack and asks the user to approve. Only then does it call n8n, which sends the email.

```
user: "send to advisor@bank.ma"  ->  FundPilot asks "yes?"  ->  user: "yes"
FundPilot --POST webhook (recipient, subject, sha256, signed link; NO identity data)--> n8n
n8n --GET signed link--> FundPilot (the ZIP, link expires in 15 min)
n8n: Gmail send with the ZIP attached
n8n --POST /callback {request_id, status: sent|failed|retry}--> FundPilot  (the ZIP is deleted on sent/failed)
```

If n8n cannot be reached or answers with an error, FundPilot can send the same file by plain SMTP instead
(`FUNDPILOT_DELIVERY_FALLBACK=smtp`, the default when SMTP is configured). It never does both for one request.

## 1. Start n8n (free, self-hosted)

**Recommended on Windows: Docker** (the `npx` route can fail when the Node version is too new for n8n's native add-on).
From the project folder: `docker compose up -d`, then open http://localhost:5678. It uses your existing `%USERPROFILE%\.n8n` data.
Add `FUNDPILOT_DELIVERY_PUBLIC_URL=http://host.docker.internal:8766` and `FUNDPILOT_DELIVERY_HOST=0.0.0.0` to `.env`
(allow Python on *private* networks if Windows Firewall asks). Stop with `docker compose down`.

Without Docker:

```powershell
# needs Node.js 20+ ; first run downloads n8n
npx n8n
# then open http://localhost:5678 and create the owner account
```
Docker also works: `docker run -it --rm -p 5678:5678 -v n8n_data:/home/node/.n8n docker.n8n.io/n8nio/n8n`
(then use `http://host.docker.internal:8766` below, and set `FUNDPILOT_DELIVERY_HOST=0.0.0.0`).
On this project's Windows machine the application-control policy has blocked native DLLs before: if `npx n8n` fails to
start, send me the error.

## 2. Import the workflow

n8n -> *Workflows* -> *Import from file* -> `n8n/fundpilot_submit.workflow.json`, then:
1. In the nodes **Secret ok?**, **Callback: sent**, **Callback: failed (Gmail)** and **Callback: failed (download)**,
   replace `CHANGE_ME_SECRET` by your secret (any long random string; the same value goes in FundPilot's `.env`).
2. Open **Send with Gmail** and pick a Gmail credential (n8n docs: *Google OAuth2 single service*; create an OAuth client
   in Google Cloud, free; while the app is in "testing" add your own address as a test user).
3. *Publish/Activate* the workflow. Copy the **Production URL** of the Webhook node.

## 3. Configure FundPilot (`.env` in the project folder)

```
FUNDPILOT_N8N_WEBHOOK_URL=http://localhost:5678/webhook/fundpilot-submit
FUNDPILOT_N8N_SECRET=<the same long random string>
# optional
FUNDPILOT_DELIVERY_PORT=8766
FUNDPILOT_DELIVERY_PUBLIC_URL=http://127.0.0.1:8766     # how n8n reaches FundPilot (Docker: http://host.docker.internal:8766)
FUNDPILOT_DELIVERY_HOST=127.0.0.1                        # 0.0.0.0 only for Docker; keep the port closed to your network
FUNDPILOT_DELIVERY_FALLBACK=smtp                         # smtp | none
FUNDPILOT_SMTP_HOST=smtp.gmail.com
FUNDPILOT_SMTP_PORT=587
FUNDPILOT_SMTP_USER=you@gmail.com
FUNDPILOT_SMTP_PASSWORD=<Gmail app password: needs 2-step verification>
FUNDPILOT_SMTP_FROM=you@gmail.com
```
The same `.env` file as the Gemini key is used (variables already set in the shell win).

## 4. Try it

Assistant page -> confirm a program (identity must be verified) -> write `send to you@example.com` -> read the summary
-> `yes`. The sidebar shows **Deliveries** with the status: `queued` -> `sent` (or `failed`, with the reason).
A request n8n never answers becomes `unknown` after 30 minutes (look at *Executions* in n8n).

## What this does and does not do

* It emails a **preparation file** (`pack.md` + `pack.json` per program). It does not submit anything to a portal:
  the Moroccan operators' portals have no public API, so the user (or the bank) submits.
* The identity fields are inside the ZIP (the user confirms that before sending). Images of the ID or selfie are never sent.
* The confirmation email after a portal submission uses a second workflow, below.
* Reminders about program deadlines (a Schedule Trigger workflow) are not included yet.
* The secret travels in a header over localhost. If n8n ever runs on another machine, put both sides behind HTTPS.
## 5. Confirmation email after a portal submission (second workflow)

After the agent submits to the portal and the receipt matches your data, FundPilot can email you the reference.

1. n8n -> *Import from file* -> `n8n/fundpilot_receipt.workflow.json`.
2. Replace `CHANGE_ME_SECRET` in **Secret ok?**, **Callback: sent** and **Callback: failed (Gmail)** by the same secret as the first workflow.
3. Open **Send with Gmail**, pick the same Gmail credential, then **Publish**. Publish again after every edit.
4. Nothing to add in `.env`: the address is derived from `FUNDPILOT_N8N_WEBHOOK_URL` (`.../fundpilot-submit` becomes `.../fundpilot-receipt`).
   Set `FUNDPILOT_N8N_RECEIPT_URL` only if you named the path differently.

The email holds the reference, programme, time, the document names with a short fingerprint, and a masked ID number (`AB•••456`).
It is sent once per reference and address. If n8n is down the submission is still saved in `data/submissions.jsonl` and listed under
"Previous submissions" in the Dossier tab; the email is reported as failed there. The status goes queued -> sent | failed through
the same callback as the pack delivery.